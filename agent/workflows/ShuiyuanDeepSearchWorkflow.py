from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
import json
import re
from typing import Any
from urllib.parse import urlparse

from agent.integrations.shuiyuan.ShuiyuanClient import ShuiyuanClient
from agent.providers.LLMClient import LLMClient
from agent.workflows.Workflow import WorkflowContext, WorkflowSpec
from agent.workflows.WorkflowConfig import DeepSearchPolicy


@dataclass(frozen=True)
class EvidenceRecord:
    """Validated, source-addressable evidence passed to the synthesizer."""

    topic_id: int
    title: str
    url: str
    posts: tuple[dict[str, Any], ...]

    def toDict(self) -> dict[str, Any]:
        return {
            "topic_id": self.topic_id,
            "title": self.title,
            "url": self.url,
            "posts": list(self.posts),
        }


def _jsonObject(text: str) -> dict[str, Any] | None:
    """Parse a JSON object from an LLM response with fenced-text tolerance."""
    match = re.search(r"\{.*\}", text or "", re.DOTALL)
    if not match:
        return None
    try:
        value = json.loads(match.group(0))
    except json.JSONDecodeError:
        return None
    return value if isinstance(value, dict) else None


class ShuiyuanDeepSearchWorkflow:
    """Bounded, read-only, multi-stage Shuiyuan research workflow.

    It reuses the process' existing ``ShuiyuanClient`` and ``LLMClient``;
    there is no second authentication path or provider client.  Search/read
    fan-out is bounded and happens outside the ordinary sequential tool batch.
    """

    WORKFLOW_ID = "shuiyuan_deepsearch"
    def __init__(self, client: ShuiyuanClient, llm_client: LLMClient, config: dict[str, int] | None = None) -> None:
        self._client = client
        self._llm = llm_client
        self._policy = DeepSearchPolicy.fromConfig(config)

    def spec(self) -> WorkflowSpec:
        return WorkflowSpec(
            workflow_id=self.WORKFLOW_ID,
            description="Bounded, read-only, evidence-driven Shuiyuan research",
            capabilities=frozenset({"shuiyuan.read"}),
            max_tool_calls=self._policy.max_tool_calls,
            max_concurrency=self._policy.max_workers,
            read_only=True,
            allowed_operations=frozenset({"search", "readTopic", "readPosts", "getUser"}),
            run=self.run,
        )

    def run(self, input_data: Any, ctx: WorkflowContext) -> dict[str, Any]:
        question, requested_queries = self._input(input_data)
        ctx.emit("run.phase", phase="plan", question=question)
        queries = requested_queries or self._plan(question)
        queries = self._validatedQueries(queries)[: self._policy.max_queries]
        if not queries:
            queries = [question]

        topics: dict[int, dict[str, Any]] = {}
        all_queries: list[str] = []
        for round_no in range(self._policy.max_rounds):
            ctx.checkAborted()
            all_queries.extend(query for query in queries if query not in all_queries)
            ctx.emit("run.phase", phase="search", round=round_no + 1, queries=queries)
            found = self._searchQueries(queries, ctx)
            for item in found:
                topic_id = self._topicId(item)
                if topic_id > 0:
                    topics.setdefault(topic_id, item)
                if len(topics) >= self._policy.max_topics:
                    break
            if round_no + 1 >= self._policy.max_rounds or len(topics) >= self._policy.max_topics:
                break
            missing = self._followupQueries(question, list(topics.values()), ctx)
            queries = [
                q for q in self._validatedQueries(missing)
                if q not in all_queries
            ][: self._policy.max_queries]
            if not queries:
                break

        ctx.checkAborted()
        selected = list(topics.values())[: self._policy.max_topics]
        ctx.emit("run.phase", phase="read", topics=len(selected))
        evidence = self._readTopics(selected, ctx)
        ctx.emit("run.phase", phase="synthesize", evidence=len(evidence))
        report = self._synthesize(question, evidence)
        return {
            "workflow_id": self.WORKFLOW_ID,
            "question": question,
            "queries": all_queries,
            "topics": selected,
            "evidence": evidence,
            "report": report,
            "read_only": True,
        }

    def _input(self, input_data: Any) -> tuple[str, list[str]]:
        if isinstance(input_data, str):
            return self._policy.validateText(input_data, "question"), []
        if isinstance(input_data, dict):
            question = str(input_data.get("question") or input_data.get("topic") or "").strip()
            queries = input_data.get("queries") or []
            if isinstance(queries, str):
                queries = [queries]
            if not isinstance(queries, list):
                queries = []
            question = self._policy.validateText(question, "question")
            return question, self._validatedQueries(queries)
        raise ValueError("DeepSearch input must be a question string or object")

    def _validatedQueries(self, queries: list[Any]) -> list[str]:
        result: list[str] = []
        for query in self._unique([str(q) for q in queries]):
            result.append(self._policy.validateText(query, "query"))
        return result

    def _plan(self, question: str) -> list[str]:
        prompt = (
            "把下面的水源研究问题拆成 3-5 个互补的 Discourse 搜索短语。"
            "只返回 JSON：{\"queries\":[\"...\"]}，不要解释。\n问题：" + question
        )
        try:
            parsed = _jsonObject(self._llm.chatDict([{"role": "user", "content": prompt}]))
            queries = parsed.get("queries", []) if parsed else []
            if isinstance(queries, list):
                return [str(q).strip() for q in queries if str(q).strip()]
        except Exception:
            pass
        return [question]

    def _searchQueries(self, queries: list[str], ctx: WorkflowContext) -> list[dict[str, Any]]:
        results: list[dict[str, Any]] = []
        workers = min(self._policy.max_workers, max(1, len(queries)))
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = {}
            for query in queries:
                ctx.consumeToolCall()
                futures[pool.submit(self._readOnlyCall, "search", query)] = query
            for future in as_completed(futures):
                ctx.checkAborted()
                query = futures[future]
                try:
                    data = future.result()
                except Exception as exc:
                    ctx.emit("run.progress", stage="search", query=query, error=str(exc))
                    continue
                for topic in (data.get("topics") or []) if isinstance(data, dict) else []:
                    if isinstance(topic, dict):
                        item = dict(topic)
                        item.setdefault("search_query", query)
                        results.append(item)
                        if sum(1 for x in results if x.get("search_query") == query) >= self._policy.max_topics_per_query:
                            break
        return results

    def _readTopics(self, topics: list[dict[str, Any]], ctx: WorkflowContext) -> list[dict[str, Any]]:
        evidence: list[dict[str, Any]] = []
        workers = min(self._policy.max_workers, max(1, len(topics)))
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = {}
            for topic in topics:
                topic_id = self._topicId(topic)
                if topic_id <= 0:
                    continue
                ctx.consumeToolCall()
                futures[pool.submit(self._readOnlyCall, "readTopic", topic_id)] = topic
            for future in as_completed(futures):
                ctx.checkAborted()
                topic = futures[future]
                try:
                    data = future.result()
                except Exception as exc:
                    ctx.emit("run.progress", stage="read", topic_id=self._topicId(topic), error=str(exc))
                    continue
                try:
                    evidence.append(self._evidence(topic, data).toDict())
                except ValueError as exc:
                    ctx.emit("run.progress", stage="evidence", topic_id=self._topicId(topic), error=str(exc))
        return evidence

    def _readOnlyCall(self, operation: str, *args: Any) -> Any:
        allowed = {"search", "readTopic", "readPosts", "getUser"}
        if operation not in allowed:
            raise RuntimeError(f"DeepSearch operation is not read-only: {operation}")
        method = getattr(self._client, operation, None)
        if not callable(method):
            raise RuntimeError(f"Shuiyuan client does not provide read operation: {operation}")
        return method(*args)

    def _followupQueries(self, question: str, topics: list[dict[str, Any]], ctx: WorkflowContext) -> list[str]:
        if not topics:
            return []
        compact = [{"id": self._topicId(t), "title": t.get("title", ""), "excerpt": t.get("excerpt", "")} for t in topics[:6]]
        prompt = (
            "检查这些水源搜索结果对研究问题还缺什么，只返回最多 3 个新的 JSON 搜索短语："
            "{\"queries\":[\"...\"]}。若没有缺口返回空数组。\n"
            + json.dumps({"question": question, "topics": compact}, ensure_ascii=False)
        )
        try:
            parsed = _jsonObject(self._llm.chatDict([{"role": "user", "content": prompt}]))
            values = parsed.get("queries", []) if parsed else []
            return [str(q).strip() for q in values if str(q).strip()] if isinstance(values, list) else []
        except Exception:
            return []

    def _synthesize(self, question: str, evidence: list[dict[str, Any]]) -> str:
        prompt = (
            "根据以下水源帖子证据回答研究问题。所有事实必须带真实 URL；区分论坛材料与推断，"
            "材料不足就明确说明。使用中文 Markdown，结构包含总览、主要发现、不确定性。\n"
            + json.dumps({"question": question, "evidence": evidence}, ensure_ascii=False)[:50000]
        )
        try:
            answer = self._llm.chatDict([{"role": "user", "content": prompt}])
            if answer.strip() and self._reportCoversEvidence(answer, evidence):
                return answer.strip()
        except Exception:
            pass
        return self._fallbackReport(question, evidence)

    def _evidence(self, topic: dict[str, Any], data: dict[str, Any]) -> EvidenceRecord:
        topic_id = self._topicId(topic)
        if topic_id <= 0:
            raise ValueError("topic_id must be positive")
        if not isinstance(data, dict):
            raise ValueError("topic response must be an object")
        posts = (data.get("post_stream") or {}).get("posts") or data.get("posts") or []
        compact_posts: list[dict[str, Any]] = []
        seen_posts: set[int] = set()
        for post in posts[:8] if isinstance(posts, list) else []:
            if not isinstance(post, dict):
                continue
            try:
                post_id = int(post.get("id") or post.get("post_id") or 0)
                post_number = int(post.get("post_number") or 0)
            except (TypeError, ValueError):
                continue
            raw = str(post.get("cooked") or post.get("raw") or "").strip()
            if post_id <= 0 or post_number <= 0 or not raw or post_id in seen_posts:
                continue
            seen_posts.add(post_id)
            compact_posts.append({
                "post_id": post_id,
                "post_number": post_number,
                "username": str(post.get("username") or "unknown"),
                "created_at": post.get("created_at"),
                "url": self._client.postUrl(topic_id, post_number),
                "raw": raw[:4000],
            })
        if not compact_posts:
            raise ValueError("topic contains no valid post evidence")
        raw_url = str(topic.get("url") or "")
        url = raw_url if raw_url.startswith(("http://", "https://")) else self._client.postUrl(topic_id, 1)
        parsed = urlparse(url)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise ValueError("topic URL must be absolute HTTP(S)")
        return EvidenceRecord(topic_id, str(topic.get("title") or "untitled"), url, tuple(compact_posts))

    @staticmethod
    def _reportCoversEvidence(report: str, evidence: list[dict[str, Any]]) -> bool:
        if not evidence:
            return False
        return all(str(item.get("url", "")) in report for item in evidence)

    def _fallbackReport(self, question: str, evidence: list[dict[str, Any]]) -> str:
        lines = ["## 总览", f"围绕“{question}”读取了 {len(evidence)} 个水源主题。", "", "## 主要发现"]
        for item in evidence:
            title = item.get("title") or "未命名主题"
            url = item.get("url", "")
            lines.append(f"- [{title}]({url})：读取到 {len(item.get('posts', []))} 条帖子证据。")
        lines.extend(["", "## 不确定性与未尽问题", "未对无法读取或缺少正文的主题作事实推断。"])
        return "\n".join(lines)

    @staticmethod
    def _topicId(topic: dict[str, Any]) -> int:
        try:
            return int(topic.get("id") or topic.get("topic_id") or 0)
        except (TypeError, ValueError):
            return 0

    @staticmethod
    def _unique(values: list[str]) -> list[str]:
        seen: set[str] = set()
        result = []
        for value in values:
            normalized = value.strip()
            if normalized and normalized not in seen:
                seen.add(normalized)
                result.append(normalized)
        return result
