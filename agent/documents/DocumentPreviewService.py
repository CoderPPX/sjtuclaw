"""Paged document preview cache service (plan §5, finance port).

Parses session attachments in a bounded background executor and caches per-digest
manifests + page/table payloads. Returns small manifests and page-sized payloads.
Multimodal OCR runs inside the same executor; results are de-duplicated per
attachment/config pair.
"""

from __future__ import annotations

from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import asdict
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import threading
from typing import Any

from agent.attachments.AttachmentService import AttachmentService
from agent.documents.DocumentConfig import ParseConfig
from agent.documents.DocumentParser import DocumentParser, ParsedDocument


class DocumentPreviewError(Exception):
    """Base error for attachment preview operations."""


class DocumentPreviewNotFoundError(DocumentPreviewError):
    """Raised when an attachment or cached preview cannot be found."""


class DocumentPreviewNotReadyError(DocumentPreviewError):
    """Raised when parsed preview content is still being prepared."""


class DocumentPreviewUnsupportedError(DocumentPreviewError):
    """Raised when an attachment type cannot be parsed for preview."""


class DocumentPreviewLocatorError(DocumentPreviewError):
    """Raised when a requested page or table index is invalid."""


class DocumentPreviewService:
    """Prepare and cache paged document previews for session attachments.

    The service deliberately returns small manifests and page-sized payloads.
    Expensive parsing, including multimodal OCR, runs in a bounded background
    executor and is de-duplicated per attachment/configuration pair.
    """

    _SUPPORTED_SUFFIXES = {
        ".pdf", ".docx", ".xlsx", ".txt", ".md", ".csv", ".json",
        ".xml", ".html",
    }

    def __init__(
        self,
        attachment_index: AttachmentService,
        parser: DocumentParser,
        parse_config: ParseConfig,
        cache_dir: Path = Path("data/document_previews"),
        max_workers: int = 2,
    ) -> None:
        self._attachment_index = attachment_index
        self._parser = parser
        self._cache_dir = cache_dir
        self._config_fingerprint = self._fingerprint(asdict(parse_config))
        self._executor = ThreadPoolExecutor(
            max_workers=max_workers,
            thread_name_prefix="document-preview",
        )
        self._lock = threading.RLock()
        self._active: dict[str, Future[None]] = {}

    def getManifest(self, session_id: str, attachment_id: str) -> dict[str, Any]:
        attachment, content = self._attachment(session_id, attachment_id)
        self._ensureSupported(attachment.filename, attachment.mime_type)
        digest = hashlib.sha256(content).hexdigest()
        cached = self._readManifest(digest)
        if cached is not None and cached.get("config_fingerprint") == self._config_fingerprint:
            return self._publicManifestForAttachment(
                cached, attachment_id, attachment.filename, attachment.mime_type,
            )

        key = self._jobKey(digest)
        with self._lock:
            running = key in self._active
        return self._baseManifest(
            attachment_id=attachment_id,
            filename=attachment.filename,
            mime_type=attachment.mime_type,
            digest=digest,
            status="parsing" if running else "pending",
        )

    def prepare(
        self,
        session_id: str,
        attachment_id: str,
        force: bool = False,
    ) -> dict[str, Any]:
        attachment, content = self._attachment(session_id, attachment_id)
        self._ensureSupported(attachment.filename, attachment.mime_type)
        digest = hashlib.sha256(content).hexdigest()
        cached = self._readManifest(digest)
        if (
            not force
            and cached is not None
            and cached.get("config_fingerprint") == self._config_fingerprint
            and cached.get("status") in {"ready", "warning"}
        ):
            return self._publicManifestForAttachment(
                cached, attachment_id, attachment.filename, attachment.mime_type,
            )

        key = self._jobKey(digest)
        with self._lock:
            existing = self._active.get(key)
            if existing is None or existing.done():
                parsing_manifest = self._baseManifest(
                    attachment_id=attachment_id,
                    filename=attachment.filename,
                    mime_type=attachment.mime_type,
                    digest=digest,
                    status="parsing",
                )
                parsing_manifest["config_fingerprint"] = self._config_fingerprint
                self._writeJson(
                    self._previewDir(digest) / "manifest.json",
                    parsing_manifest,
                )
                future = self._executor.submit(
                    self._parseAndPersist,
                    attachment_id,
                    attachment.filename,
                    attachment.mime_type,
                    content,
                    digest,
                )
                self._active[key] = future
                future.add_done_callback(lambda _: self._finishJob(key))

        return self._baseManifest(
            attachment_id=attachment_id,
            filename=attachment.filename,
            mime_type=attachment.mime_type,
            digest=digest,
            status="parsing",
        )

    def getPage(
        self,
        session_id: str,
        attachment_id: str,
        page: int,
    ) -> dict[str, Any]:
        manifest, digest = self._readyManifest(session_id, attachment_id)
        page_count = int(manifest.get("page_count", 0))
        if page < 1 or page > page_count:
            raise DocumentPreviewLocatorError(
                f"Page must be between 1 and {page_count}"
            )
        page_path = self._previewDir(digest) / "pages" / f"{page:04d}.md"
        try:
            markdown = page_path.read_text(encoding="utf-8")
        except OSError as e:
            raise DocumentPreviewNotFoundError("Cached preview page not found") from e
        descriptors = manifest.get("pages", [])
        descriptor = descriptors[page - 1] if page <= len(descriptors) else {}
        return {
            "attachment_id": attachment_id,
            "page": page,
            "page_count": page_count,
            "label": descriptor.get("label", f"第 {page} 页"),
            "locator_type": descriptor.get("locator_type", "page"),
            "locator": descriptor.get("locator", page),
            "markdown": markdown,
            "warnings": manifest.get("warnings", []),
        }

    def getTable(
        self,
        session_id: str,
        attachment_id: str,
        table_index: int,
    ) -> dict[str, Any]:
        manifest, digest = self._readyManifest(session_id, attachment_id)
        table_count = int(manifest.get("table_count", 0))
        if table_index < 1 or table_index > table_count:
            raise DocumentPreviewLocatorError(
                f"Table must be between 1 and {table_count}"
            )
        table_path = self._previewDir(digest) / "tables" / f"{table_index:04d}.json"
        try:
            rows = json.loads(table_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as e:
            raise DocumentPreviewNotFoundError("Cached preview table not found") from e
        return {
            "attachment_id": attachment_id,
            "table_index": table_index,
            "table_count": table_count,
            "rows": rows,
        }

    def waitForPreview(
        self,
        session_id: str,
        attachment_id: str,
        timeout: float = 10.0,
    ) -> dict[str, Any]:
        """Wait for an in-flight parse. Intended for tests and non-HTTP callers."""
        attachment, content = self._attachment(session_id, attachment_id)
        digest = hashlib.sha256(content).hexdigest()
        key = self._jobKey(digest)
        with self._lock:
            future = self._active.get(key)
        if future is not None:
            future.result(timeout=timeout)
        return self.getManifest(session_id, attachment_id)

    def _parseAndPersist(
        self,
        attachment_id: str,
        filename: str,
        mime_type: str,
        content: bytes,
        digest: str,
    ) -> None:
        try:
            document = self._parser.parseAttachment(content, mime_type, filename)
            manifest = self._writeDocument(
                attachment_id, filename, mime_type, digest, document,
            )
        except Exception as e:
            manifest = self._baseManifest(
                attachment_id=attachment_id,
                filename=filename,
                mime_type=mime_type,
                digest=digest,
                status="error",
            )
            manifest["error"] = str(e)
            manifest["config_fingerprint"] = self._config_fingerprint
            self._writeJson(self._previewDir(digest) / "manifest.json", manifest)

    def _writeDocument(
        self,
        attachment_id: str,
        filename: str,
        mime_type: str,
        digest: str,
        document: ParsedDocument,
    ) -> dict[str, Any]:
        preview_dir = self._previewDir(digest)
        pages_dir = preview_dir / "pages"
        tables_dir = preview_dir / "tables"
        pages_dir.mkdir(parents=True, exist_ok=True)
        tables_dir.mkdir(parents=True, exist_ok=True)

        descriptors: list[dict[str, Any]] = []
        suffix = Path(filename).suffix.lower()
        for number, page_text in enumerate(document.pages, 1):
            self._writeText(pages_dir / f"{number:04d}.md", page_text)
            descriptors.append(self._pageDescriptor(suffix, page_text, number))
        for number, table in enumerate(document.tables, 1):
            self._writeJson(tables_dir / f"{number:04d}.json", table)

        status = "warning" if document.warnings else "ready"
        manifest = self._baseManifest(
            attachment_id=attachment_id,
            filename=filename,
            mime_type=mime_type,
            digest=digest,
            status=status,
        )
        manifest.update({
            "parser": document.parser,
            "page_count": document.page_count,
            "table_count": len(document.tables),
            "warnings": list(document.warnings),
            "pages": descriptors,
            "config_fingerprint": self._config_fingerprint,
        })
        self._writeJson(preview_dir / "manifest.json", manifest)
        return manifest

    def _readyManifest(
        self,
        session_id: str,
        attachment_id: str,
    ) -> tuple[dict[str, Any], str]:
        attachment, content = self._attachment(session_id, attachment_id)
        digest = hashlib.sha256(content).hexdigest()
        manifest = self._readManifest(digest)
        if manifest is None or manifest.get("config_fingerprint") != self._config_fingerprint:
            raise DocumentPreviewNotReadyError("Parsed preview has not been prepared")
        status = manifest.get("status")
        if status == "error":
            raise DocumentPreviewError(str(manifest.get("error") or "Document parsing failed"))
        if status not in {"ready", "warning"}:
            raise DocumentPreviewNotReadyError("Parsed preview is still being prepared")
        if manifest.get("attachment_id") != attachment_id:
            manifest = dict(manifest)
            manifest["attachment_id"] = attachment_id
            manifest["filename"] = attachment.filename
        return manifest, digest

    def _attachment(self, session_id: str, attachment_id: str) -> tuple[Any, bytes]:
        attachment = self._attachment_index.get(session_id, attachment_id)
        if attachment is None:
            raise DocumentPreviewNotFoundError("Attachment not found")
        content = self._attachment_index.loadContent(session_id, attachment_id)
        if content is None:
            raise DocumentPreviewNotFoundError("Attachment file not found")
        return attachment, content

    def _ensureSupported(self, filename: str, mime_type: str) -> None:
        suffix = Path(filename).suffix.lower()
        if suffix not in self._SUPPORTED_SUFFIXES and not mime_type.startswith("text/"):
            raise DocumentPreviewUnsupportedError(
                f"Preview is not supported for {filename}"
            )

    def _baseManifest(
        self,
        attachment_id: str,
        filename: str,
        mime_type: str,
        digest: str,
        status: str,
    ) -> dict[str, Any]:
        suffix = Path(filename).suffix.lower()
        views = ["raw", "parsed"]
        if suffix in {".pdf", ".docx", ".xlsx"}:
            views.append("tables")
        return {
            "attachment_id": attachment_id,
            "filename": filename,
            "mime_type": mime_type,
            "status": status,
            "parser": "",
            "page_count": 0,
            "table_count": 0,
            "warnings": [],
            "views": views,
            "pages": [],
            "content_sha256": digest,
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }

    def _publicManifestForAttachment(
        self,
        manifest: dict[str, Any],
        attachment_id: str,
        filename: str,
        mime_type: str,
    ) -> dict[str, Any]:
        public = {
            key: value for key, value in manifest.items()
            if key != "config_fingerprint"
        }
        public.update({
            "attachment_id": attachment_id,
            "filename": filename,
            "mime_type": mime_type,
        })
        return public

    def _pageDescriptor(
        self,
        suffix: str,
        page_text: str,
        number: int,
    ) -> dict[str, Any]:
        if suffix == ".xlsx":
            match = re.search(r"^##\s+Sheet:\s*(.+)$", page_text, re.MULTILINE)
            sheet = match.group(1).strip() if match else f"工作表 {number}"
            return {
                "number": number,
                "label": sheet,
                "locator_type": "sheet",
                "locator": sheet,
            }
        if suffix == ".docx":
            return {
                "number": number,
                "label": "文档正文",
                "locator_type": "section",
                "locator": "document",
            }
        return {
            "number": number,
            "label": f"第 {number} 页",
            "locator_type": "page",
            "locator": number,
        }

    def _finishJob(self, key: str) -> None:
        with self._lock:
            self._active.pop(key, None)

    def _jobKey(self, digest: str) -> str:
        return f"{digest}:{self._config_fingerprint}"

    def _previewDir(self, digest: str) -> Path:
        return self._cache_dir / digest

    def _readManifest(self, digest: str) -> dict[str, Any] | None:
        path = self._previewDir(digest) / "manifest.json"
        try:
            value = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None
        return value if isinstance(value, dict) else None

    def _writeJson(self, path: Path, value: Any) -> None:
        self._writeText(path, json.dumps(value, ensure_ascii=False, indent=2))

    def _writeText(self, path: Path, value: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_name(f".{path.name}.{threading.get_ident()}.tmp")
        temporary.write_text(value, encoding="utf-8")
        os.replace(temporary, path)

    def _fingerprint(self, value: Any) -> str:
        payload = json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]
