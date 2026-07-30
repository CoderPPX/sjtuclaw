"""Document parser: structured text + tables from PDF/DOCX/XLSX/text (plan §3).

PDF routing: sample the text layer; parse locally with pdfplumber when the text
quality is good, otherwise render pages with pypdfium2 and OCR each page via the
multimodal backend. ``method`` overrides routing: ``local`` | ``multimodal`` | ``auto``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from io import BytesIO
from pathlib import Path
import re
from typing import Any
import unicodedata

from agent.documents.DocumentConfig import ParseConfig
from agent.documents.MultimodalDocumentBackend import MultimodalDocumentBackend


class DocumentParseError(Exception):
    """Raised when a document cannot be parsed into structured text."""


@dataclass(frozen=True)
class ParsedDocument:
    text: str
    pages: list[str]
    tables: list[list[list[str]]]
    source: str
    page_count: int
    parser: str = "local"
    warnings: list[str] = field(default_factory=list)


class DocumentParser:
    """Parse supported local document formats into page-marked text."""

    _TEXT_EXTENSIONS = {".txt", ".md", ".csv", ".json", ".xml", ".html"}

    def __init__(
        self,
        config: ParseConfig,
        multimodal_backend: MultimodalDocumentBackend | None = None,
    ) -> None:
        self._config = config
        self._multimodal_backend = multimodal_backend

    def parseAttachment(
        self,
        content: bytes,
        mime_type: str,
        filename: str,
    ) -> ParsedDocument:
        if not content:
            raise DocumentParseError(f"Document is empty: {filename}")
        suffix = Path(filename).suffix.lower()
        try:
            if suffix == ".pdf" or mime_type == "application/pdf":
                return self._parsePdf(content, filename)
            if suffix == ".docx" or mime_type.endswith("wordprocessingml.document"):
                return self._parseDocx(content, filename)
            if suffix == ".xlsx" or mime_type.endswith("spreadsheetml.sheet"):
                return self._parseXlsx(content, filename)
            if suffix in self._TEXT_EXTENSIONS or mime_type.startswith("text/"):
                return self._parseText(content, filename)
        except DocumentParseError:
            raise
        except Exception as e:  # library-specific errors become one public error
            raise DocumentParseError(f"Failed to parse {filename}: {e}") from e
        raise DocumentParseError(
            f"Unsupported document format for {filename} ({mime_type or 'unknown MIME'})"
        )

    def parseWorkspaceFile(self, path: Path) -> ParsedDocument:
        if not path.is_file():
            raise DocumentParseError(f"Not a file: {path}")
        try:
            content = path.read_bytes()
        except OSError as e:
            raise DocumentParseError(f"Failed to read {path}: {e}") from e
        return self.parseAttachment(content, self._mimeForSuffix(path.suffix.lower()), path.name)

    def _parsePdf(self, content: bytes, source: str) -> ParsedDocument:
        method = self._config.method
        if method == "local":
            return self._parsePdfLocal(content, source)
        if method == "multimodal":
            return self._parsePdfMultimodal(content, source, forced=True)
        if self._pdfNeedsMultimodal(content, source):
            return self._parsePdfMultimodal(content, source, forced=False)
        return self._parsePdfLocal(content, source)

    def _parsePdfLocal(self, content: bytes, source: str) -> ParsedDocument:
        try:
            import pdfplumber
        except ImportError as e:
            raise DocumentParseError(
                "PDF parsing requires pdfplumber; install requirements.txt"
            ) from e

        pages: list[str] = []
        all_tables: list[list[list[str]]] = []
        warnings: list[str] = []
        with pdfplumber.open(BytesIO(content)) as pdf:
            total_pages = len(pdf.pages)
            limit = min(total_pages, self._config.max_pages)
            for page_number, page in enumerate(pdf.pages[:limit], 1):
                page_text = page.extract_text() or ""
                page_tables: list[list[list[str]]] = []
                for raw_table in page.extract_tables() or []:
                    normalized = self._normalizeTable(raw_table)
                    if normalized:
                        page_tables.append(normalized)
                        all_tables.append(normalized)
                parts = [page_text.strip()] if page_text.strip() else []
                for table_number, table in enumerate(page_tables, 1):
                    parts.append(self._tableToMarkdown(table, table_number))
                pages.append("\n\n".join(parts).strip())
            if total_pages > limit:
                warnings.append(
                    f"PDF truncated at {limit} pages; {total_pages - limit} pages were not parsed."
                )
        return self._buildDocument(source, pages, all_tables, warnings, parser="local")

    def _pdfNeedsMultimodal(self, content: bytes, source: str) -> bool:
        try:
            import pdfplumber
        except ImportError as e:
            raise DocumentParseError(
                "PDF routing requires pdfplumber; install requirements.txt"
            ) from e

        try:
            with pdfplumber.open(BytesIO(content)) as pdf:
                sample = pdf.pages[:min(3, len(pdf.pages), self._config.max_pages)]
                if not sample:
                    raise DocumentParseError("PDF contains no pages")
                char_counts: list[int] = []
                garbled = 0
                total_chars = 0
                complex_pages = 0
                for page in sample:
                    try:
                        text = page.extract_text() or ""
                    except Exception:
                        text = ""
                    compact = re.sub(r"\s+", "", text)
                    char_counts.append(len(compact))
                    total_chars += len(compact)
                    garbled += sum(
                        char == "�"
                        or (unicodedata.category(char).startswith("C") and not char.isspace())
                        for char in compact
                    )
                    try:
                        words = page.extract_words() or []
                    except Exception:
                        words = []
                    width = float(getattr(page, "width", 0) or 0)
                    if width > 0 and len(words) >= 30:
                        centers = [
                            (float(word.get("x0", 0)) + float(word.get("x1", 0))) / 2
                            for word in words
                        ]
                        left = sum(center < width * 0.42 for center in centers)
                        right = sum(center > width * 0.58 for center in centers)
                        middle = len(centers) - left - right
                        if left >= 8 and right >= 8 and middle <= len(centers) * 0.12:
                            complex_pages += 1
        except DocumentParseError:
            raise
        except Exception as e:
            raise DocumentParseError(f"Failed to inspect PDF {source}: {e}") from e

        blank_ratio = sum(count < 20 for count in char_counts) / len(char_counts)
        garbled_ratio = garbled / max(total_chars, 1)
        complex_ratio = complex_pages / len(char_counts)
        # Route to OCR only when the text layer is actually poor (mostly blank,
        # garbled, or multi-column). A short-but-clean text layer (slide titles,
        # sparse pages) parses locally - length alone is not an OCR signal; the
        # old ``average_chars < 40`` clause misrouted such PDFs and hard-failed
        # whenever no multimodal backend was configured.
        return (
            blank_ratio >= 0.5
            or garbled_ratio > 0.03
            or complex_ratio >= 0.5
        )

    def _parsePdfMultimodal(
        self,
        content: bytes,
        source: str,
        forced: bool,
    ) -> ParsedDocument:
        if self._multimodal_backend is None:
            route = "forced multimodal parsing" if forced else "automatic OCR fallback"
            raise DocumentParseError(
                f"{source} requires {route}, but no multimodal backend is configured"
            )
        try:
            import pypdfium2 as pdfium
        except ImportError as e:
            raise DocumentParseError(
                "Multimodal PDF parsing requires pypdfium2; install requirements.txt"
            ) from e

        pages: list[str] = []
        warnings: list[str] = []
        successful_pages = 0
        try:
            pdf = pdfium.PdfDocument(content)
        except Exception as e:
            raise DocumentParseError(f"Failed to render {source}: {e}") from e
        try:
            total_pages = len(pdf)
            limit = min(total_pages, self._config.max_pages)
            for page_index in range(limit):
                page_number = page_index + 1
                page = pdf[page_index]
                bitmap = None
                try:
                    bitmap = page.render(scale=2.0)
                    image = bitmap.to_pil()
                    buffer = BytesIO()
                    image.save(buffer, format="PNG")
                    markdown = self._multimodal_backend.convertPage(
                        buffer.getvalue(), page_number, source,
                    ).strip()
                    if not markdown:
                        raise DocumentParseError("multimodal backend returned empty Markdown")
                    pages.append(markdown)
                    successful_pages += 1
                except Exception as e:
                    pages.append("")
                    warnings.append(f"Page {page_number} multimodal parsing failed: {e}")
                finally:
                    if bitmap is not None:
                        bitmap.close()
                    page.close()
            if total_pages > limit:
                warnings.append(
                    f"PDF truncated at {limit} pages; {total_pages - limit} pages were not parsed."
                )
        finally:
            pdf.close()
        if successful_pages == 0:
            detail = warnings[0] if warnings else "no pages were converted"
            raise DocumentParseError(f"Failed to parse {source} with multimodal OCR: {detail}")
        if not forced:
            warnings.insert(0, "PDF text layer was low quality; used multimodal OCR.")
        return self._buildDocument(
            source, pages, [], warnings, parser="multimodal",
        )

    def _parseDocx(self, content: bytes, source: str) -> ParsedDocument:
        try:
            from docx import Document
        except ImportError as e:
            raise DocumentParseError(
                "DOCX parsing requires python-docx; install requirements.txt"
            ) from e

        document = Document(BytesIO(content))
        parts = [p.text.strip() for p in document.paragraphs if p.text.strip()]
        tables: list[list[list[str]]] = []
        for table_number, table in enumerate(document.tables, 1):
            raw = [[cell.text for cell in row.cells] for row in table.rows]
            normalized = self._normalizeTable(raw)
            if normalized:
                tables.append(normalized)
                parts.append(self._tableToMarkdown(normalized, table_number))
        page = "\n\n".join(parts).strip()
        return self._buildDocument(source, [page], tables, [])

    def _parseXlsx(self, content: bytes, source: str) -> ParsedDocument:
        try:
            from openpyxl import load_workbook
        except ImportError as e:
            raise DocumentParseError(
                "XLSX parsing requires openpyxl; install requirements.txt"
            ) from e

        workbook = load_workbook(BytesIO(content), read_only=True, data_only=True)
        pages: list[str] = []
        tables: list[list[list[str]]] = []
        warnings: list[str] = []
        try:
            for sheet in workbook.worksheets:
                rows: list[list[Any]] = []
                for row_number, row in enumerate(sheet.iter_rows(values_only=True), 1):
                    if row_number > self._config.max_table_rows:
                        warnings.append(
                            f"Sheet {sheet.title!r} truncated at "
                            f"{self._config.max_table_rows} rows."
                        )
                        break
                    values = list(row)
                    if any(value is not None and str(value).strip() for value in values):
                        rows.append(values)
                table = self._normalizeTable(rows)
                if table:
                    tables.append(table)
                    body = self._tableToMarkdown(table, 1)
                else:
                    body = "(empty sheet)"
                pages.append(f"## Sheet: {sheet.title}\n\n{body}")
        finally:
            workbook.close()
        return self._buildDocument(source, pages, tables, warnings)

    def _parseText(self, content: bytes, source: str) -> ParsedDocument:
        text = content.decode("utf-8-sig", errors="replace")
        return self._buildDocument(source, [text], [], [])

    def _buildDocument(
        self,
        source: str,
        pages: list[str],
        tables: list[list[list[str]]],
        warnings: list[str],
        parser: str = "local",
    ) -> ParsedDocument:
        marked_pages = [
            f"=== Page {number} ===\n{page}" for number, page in enumerate(pages, 1)
        ]
        text = "\n\n".join(marked_pages)
        if warnings:
            text += "\n\n=== Parse Warnings ===\n" + "\n".join(f"- {w}" for w in warnings)
        if len(text) > self._config.max_chars:
            omitted = len(text) - self._config.max_chars
            text = text[:self._config.max_chars] + f"\n...[truncated, {omitted} more characters]"
            warnings = [*warnings, f"Text truncated at {self._config.max_chars} characters."]
        return ParsedDocument(
            text=text,
            pages=pages,
            tables=tables,
            source=source,
            page_count=len(pages),
            parser=parser,
            warnings=warnings,
        )

    def _normalizeTable(self, rows: list[list[Any]]) -> list[list[str]]:
        normalized: list[list[str]] = []
        for raw_row in rows[:self._config.max_table_rows]:
            row = ["" if cell is None else str(cell).strip() for cell in raw_row]
            if any(row):
                normalized.append(row)
        if not normalized:
            return []
        width = max(len(row) for row in normalized)
        return [row + [""] * (width - len(row)) for row in normalized]

    def _tableToMarkdown(self, table: list[list[str]], number: int) -> str:
        if not table:
            return ""

        def escape(cell: str) -> str:
            return cell.replace("|", "\\|").replace("\n", " ")

        header = table[0]
        lines = [f"#### Table {number}", "| " + " | ".join(map(escape, header)) + " |"]
        lines.append("| " + " | ".join("---" for _ in header) + " |")
        for row in table[1:]:
            lines.append("| " + " | ".join(map(escape, row)) + " |")
        return "\n".join(lines)

    def _mimeForSuffix(self, suffix: str) -> str:
        return {
            ".pdf": "application/pdf",
            ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            ".csv": "text/csv",
            ".md": "text/markdown",
            ".txt": "text/plain",
            ".json": "application/json",
            ".xml": "application/xml",
            ".html": "text/html",
        }.get(suffix, "application/octet-stream")
