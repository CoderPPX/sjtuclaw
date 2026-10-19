from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from contextvars import copy_context
from dataclasses import dataclass
import json
import re
import threading
import time
from typing import Any
from urllib.parse import urlparse

from agent.integrations.shuiyuan.ShuiyuanClient import ShuiyuanClient, ShuiyuanApiError
from agent.workflows.Workflow import (
    WorkflowAborted,
    WorkflowBudgetExceeded,
    WorkflowContext,
    WorkflowSpec,
)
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


def _isRateLimited(error: Exception) -> bool:
    """Detect a 429 without touching ShuiyuanApiError's (string-only) surface."""
    message = str(error)
    return "429" in message or "Rate limited" in message


# The planner expands one topic into diverse queries (synonyms, abbreviations,
# EN/CN variants, Discourse operators), one per parallel search agent.
_PLAN_PROMPT = (
    "把下面的水源研究问题拆成 3-5 个多样化的论坛搜索查询，覆盖不同角度：同义词、"
    "别称、缩写、中英文写法、口语/黑话说法、相关联的概念或事件。大多数查询用 1~3 "
    "个简短关键词（Discourse 全文搜索对长句效果差，中文不要加引号）。只返回 JSON："
    '{"queries":[{"q":"搜索词","angle":"该查询覆盖的角度"}]}，不要解释。\n问题：'
)

# One agent reads its query's top topics and digests them, mining the actual
# post content (not just search excerpts) for follow-up queries.
_AGENT_SYSTEM = (
    "你是一名论坛调研 agent。你会拿到：一个研究主题、你负责的搜索查询、以及水源社区"
    "论坛的搜索结果和帖子正文。任务：\n"
    "1. 判断哪些帖子与主题真正相关，总结其中的关键信息（观点、事实、数据、时间线、"
    "争议）。\n"
    "2. 从材料中发掘线索：帖子里提到的其他事件、术语、活动、人物、相关讨论标题等，"
    "转化为值得进一步搜索的新查询词。\n"
    "只依据给定材料，不要编造。只返回 JSON，不要解释。"
)


class ShuiyuanDeepSearchWorkflow:
    """Bounded, read-only, agent-centric Shuiyuan research workflow.

    Each round fans out one agent per query: search the forum, read the top
    unseen topics (full post text), digest the material into findings + follow-up
    queries, then seed the next round with those discovered queries. A final
    synthesis merges all agent digests and evidence into a cited Markdown report.

    It reuses the process' existing ``ShuiyuanClient`` and ``LLMClient``; there
    is no second authentication path or provider client. Search/read fan-out is
    bounded (per-agent and global topic caps, tool-call budget) and happens
    outside the ordinary sequential tool batch.
    """

    WORKFLOW_ID = "shuiyuan_deepsearch"
    def __init__(self, client: ShuiyuanClient, llm_client: Any, config: dict[str, int] | None = None) -> None:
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
        planned = requested_queries if requested_queries else [a["q"] for a in self._plan(question)]
        queue = [{"q": q, "angle": "多角度"} for q in self._validatedQueries(planned)]
        if not queue:
            queue = [{"q": question, "angle": "原始话题"}]
        queue = queue[: self._policy.max_queries]

        seen_topics: dict[int, dict[str, Any]] = {}
        read_pairs: list[tuple[dict[str, Any], dict[str, Any]]] = []
        lock = threading.Lock()
        all_queries: list[str] = []
        executed: set[str] = set()
        agent_results: list[dict[str, Any]] = []

        for round_no in range(1, self._policy.max_rounds + 1):
            ctx.checkAborted()
            batch = [a for a in queue if a["q"] not in executed][: self._policy.agents_per_round]
            if not batch:
                break
            for agent in batch:
                executed.add(agent["q"])
                all_queries.append(agent["q"])
            ctx.emit("run.phase", phase="search", round=round_no, queries=[a["q"] for a in batch])
            round_results = self._runRound(batch, round_no, question, ctx, seen_topics, read_pairs, lock)
            agent_results.extend(round_results)
            next_queue = [
                {"q": q, "angle": "论坛内容中发掘的线索"}
                for q in self._collectFollowups(round_results)
            ]
            ctx.emit("run.phase", phase="round_done", round=round_no, followups=[a["q"] for a in next_queue])
            if round_no >= self._policy.max_rounds or not next_queue:
                break
            queue = next_queue[: self._policy.max_queries]

        ctx.checkAborted()
        if not agent_results:
            raise RuntimeError("所有搜索 agent 均失败，请检查授权与网络后重试。")
        selected = list(seen_topics.values())[: self._policy.max_topics]
        ctx.emit("run.phase", phase="read", topics=len(selected))
        evidence = self._buildEvidence(read_pairs, ctx)
        ctx.emit("run.phase", phase="synthesize", evidence=len(evidence))
        report = self._synthesize(question, evidence, agent_results)
        return {
            "workflow_id": self.WORKFLOW_ID,
            "question": question,
            "queries": all_queries,
            "topics": selected,
            "evidence": evidence,
            "agents": agent_results,
            "followup_queries": self._unique(self._collectFollowups(agent_results)),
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

    def _plan(self, question: str) -> list[dict[str, str]]:
        """Expand the topic into diverse queries with an angle each.

        Accepts both the current {"queries":[{"q","angle"}]} contract and the
        legacy {"queries":["..."]} string-list form; falls back to the raw
        question when the planner misbehaves.
        """
        try:
            parsed = _jsonObject(self._llm.chatDict([{"role": "user", "content": _PLAN_PROMPT + question}]))
        except Exception:
            parsed = None
        queries: list[dict[str, str]] = []
        if parsed and isinstance(parsed.get("queries"), list):
            for item in parsed["queries"]:
                if isinstance(item, dict):
                    q = str(item.get("q") or "").strip()
                    angle = str(item.get("angle") or "").strip()
                else:
                    q = str(item).strip()
                    angle = ""
                if q:
                    queries.append({"q": q, "angle": angle or "多角度"})
        if not queries:
            return [{"q": question, "angle": "原始话题"}]
        return queries

    def _runRound(self, batch, round_no, question, ctx, seen_topics, read_pairs, lock) -> list[dict[str, Any]]:
        """Fan one agent out per query; bounded by max_workers parallelism."""
        workers = min(self._policy.max_workers, max(1, len(batch)))
        results: list[dict[str, Any]] = []
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = {}
            for index, agent in enumerate(batch):
                ctx.consumeToolCall()  # one search per agent
                futures[
                    pool.submit(
                        copy_context().run, self._runAgent,
                        agent["q"], agent["angle"], round_no, question,
                        ctx, seen_topics, read_pairs, lock, index,
                    )
                ] = agent["q"]
            for future in as_completed(futures):
                ctx.checkAborted()
                query = futures[future]
                try:
                    result = future.result()
                except (WorkflowAborted, WorkflowBudgetExceeded):
                    raise
                except Exception as exc:
                    ctx.emit("run.progress", stage="agent-error", round=round_no, query=query, error=str(exc))
                    continue
                if result is not None:
                    results.append(result)
        return results

    def _runAgent(self, query, angle, round_no, question, ctx, seen_topics, read_pairs, lock, index) -> dict[str, Any]:
        self._sleep(index * self._policy.stagger_ms / 1000.0, ctx)
        ctx.emit("run.progress", stage="agent-start", round=round_no, query=query, angle=angle)
        search_data = self._callWithRetry("search", query, ctx=ctx, operation_label=query)
        topics = (search_data.get("topics") or []) if isinstance(search_data, dict) else []
        ctx.emit("run.progress", stage="agent-search", query=query, found=len(topics))

        # Read the top unseen topics for real content (not just titles/blurbs),
        # bounded per agent and globally so concurrent agents never duplicate.
        topic_reads: list[tuple[dict[str, Any], dict[str, Any]]] = []
        read_count = 0
        for topic in topics:
            if read_count >= self._policy.max_topics_per_query:
                break
            if not isinstance(topic, dict):
                continue
            topic_id = self._topicId(topic)
            if topic_id <= 0:
                continue
            with lock:
                if topic_id in seen_topics or len(seen_topics) >= self._policy.max_topics:
                    continue
                seen_topics[topic_id] = topic
            read_count += 1
            ctx.consumeToolCall()  # one readTopic per topic
            ctx.emit("run.progress", stage="agent-read", topic_id=topic_id, title=topic.get("title", ""))
            try:
                data = self._callWithRetry("readTopic", topic_id, ctx=ctx, operation_label=f"topic {topic_id}")
            except (WorkflowAborted, WorkflowBudgetExceeded):
                raise
            except Exception as exc:
                ctx.emit("run.progress", stage="read-error", topic_id=topic_id, error=str(exc))
                continue
            pair = (topic, data)
            topic_reads.append(pair)
            with lock:
                read_pairs.append(pair)

        material = self._agentMaterial(query, search_data, topic_reads)
        ctx.emit("run.progress", stage="agent-digest", query=query)
        digest = self._agentDigest(question, query, angle, material)
        digest.update({"query": query, "angle": angle, "round": round_no})
        return digest

    def _callWithRetry(self, operation: str, *args: Any, ctx: WorkflowContext, operation_label: str = "", retries: int = 3, base_delay: float = 2.0, max_delay: float = 30.0) -> Any:
        """Call a read operation, retrying only forum rate limits (429).

        Non-rate-limit failures (auth, network, contract) propagate immediately;
        the caller treats them as best-effort and skips that topic/query.
        """
        last_error: ShuiyuanApiError | None = None
        for attempt in range(retries):
            ctx.checkAborted()
            try:
                return self._readOnlyCall(operation, *args)
            except (WorkflowAborted, WorkflowBudgetExceeded):
                raise
            except ShuiyuanApiError as error:
                last_error = error
                if not _isRateLimited(error) or attempt == retries - 1:
                    raise
                wait = min(base_delay * (2 ** attempt), max_delay)
                ctx.emit("run.progress", stage="retry", operation=operation, target=operation_label or str(args), attempt=attempt + 1, wait=wait)
                self._sleep(wait, ctx)
        raise last_error  # pragma: no cover - loop returns or raises above

    def _agentMaterial(self, query: str, search_data: dict[str, Any], topic_reads: list[tuple[dict[str, Any], dict[str, Any]]]) -> str:
        parts = [f"### 搜索查询\n{query}"]
        topics = (search_data.get("topics") or []) if isinstance(search_data, dict) else []
        if topics:
            lines = []
            for topic in topics:
                if not isinstance(topic, dict):
                    continue
                bits = [f"- [{topic.get('title') or '未命名'}]({topic.get('url') or ''})"]
                if topic.get("posts_count") is not None:
                    bits.append(f"（{topic['posts_count']} 帖）")
                lines.append("".join(bits))
            parts.append("### 命中主题\n" + "\n".join(lines))
        else:
            parts.append("### 命中主题\n(无结果)")
        for topic, data in topic_reads:
            posts = (data.get("post_stream") or {}).get("posts") or data.get("posts") or []
            lines = []
            for post in posts[: self._policy.posts_per_topic] if isinstance(posts, list) else []:
                if not isinstance(post, dict):
                    continue
                raw = re.sub(r"\s+", " ", str(post.get("raw") or post.get("cooked") or "").strip())
                if not raw:
                    continue
                lines.append(f"  - #{post.get('post_number')} @{post.get('username') or 'unknown'}: {raw[: self._policy.max_read_length]}")
            if lines:
                title = topic.get("title") or "未命名主题"
                url = topic.get("url") or ""
                parts.append(f"### 主题正文节选：[{title}]({url})\n" + "\n".join(lines))
        return "\n\n".join(parts)

    def _agentDigest(self, question: str, query: str, angle: str, material: str) -> dict[str, Any]:
        prompt = (
            _AGENT_SYSTEM
            + f"\n研究主题：{question}\n\n你负责的查询（角度：{angle}）：{query}\n\n论坛原始材料：\n"
            + material[:20000]
            + '\n\n输出 JSON：{"summary":"本查询角度下的调研总结（2-5 句，无相关内容则说明）",'
            + '"findings":["关键发现1", "..."],"relevant_topics":[{"id":123,"title":"...","url":"...","why":"为何相关"}],'
            + '"followup_queries":["从材料中发掘的新搜索词（0-4 个，必须来自材料中出现的线索）"]}'
        )
        try:
            parsed = _jsonObject(self._llm.chatDict([{"role": "user", "content": prompt}]))
        except Exception:
            parsed = None
        if not parsed:
            return {"summary": "", "findings": [], "relevant_topics": [], "followup_queries": []}
        findings = parsed.get("findings") or []
        followups = parsed.get("followup_queries") or []
        return {
            "summary": str(parsed.get("summary") or "").strip(),
            "findings": [str(f).strip() for f in findings if str(f).strip()] if isinstance(findings, list) else [],
            "relevant_topics": [t for t in (parsed.get("relevant_topics") or []) if isinstance(t, dict)] if isinstance(parsed.get("relevant_topics"), list) else [],
            "followup_queries": [str(q).strip() for q in followups if str(q).strip()] if isinstance(followups, list) else [],
        }

    def _collectFollowups(self, agent_results: list[dict[str, Any]]) -> list[str]:
        seen: set[str] = set()
        followups: list[str] = []
        for result in agent_results:
            for q in result.get("followup_queries") or []:
                normalized = str(q).strip()
                if normalized and normalized not in seen:
                    seen.add(normalized)
                    followups.append(normalized)
        return followups

    def _buildEvidence(self, read_pairs: list[tuple[dict[str, Any], dict[str, Any]]], ctx: WorkflowContext) -> list[dict[str, Any]]:
        evidence: list[dict[str, Any]] = []
        seen: set[int] = set()
        for topic, data in read_pairs:
            topic_id = self._topicId(topic)
            if topic_id in seen:
                continue
            seen.add(topic_id)
            try:
                evidence.append(self._evidence(topic, data).toDict())
            except ValueError as exc:
                ctx.emit("run.progress", stage="evidence", topic_id=topic_id, error=str(exc))
        return evidence

    def _readOnlyCall(self, operation: str, *args: Any) -> Any:
        allowed = {"search", "readTopic", "readPosts", "getUser"}
        if operation not in allowed:
            raise RuntimeError(f"DeepSearch operation is not read-only: {operation}")
        method = getattr(self._client, operation, None)
        if not callable(method):
            raise RuntimeError(f"Shuiyuan client does not provide read operation: {operation}")
        return method(*args)

    def _synthesize(self, question: str, evidence: list[dict[str, Any]], agent_results: list[dict[str, Any]]) -> str:
        agents = [
            {
                "query": result.get("query", ""),
                "angle": result.get("angle", ""),
                "summary": result.get("summary", ""),
                "findings": result.get("findings", []),
            }
            for result in agent_results
        ]
        payload = {"question": question, "evidence": evidence, "agent_digests": agents}
        prompt = (
            "根据以下水源帖子证据回答研究问题。所有事实必须带真实 URL；区分论坛材料与推断，"
            "材料不足就明确说明。使用中文 Markdown，结构包含总览、主要发现、不确定性。\n"
            + json.dumps(payload, ensure_ascii=False)[:50000]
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

    def _sleep(self, seconds: float, ctx: WorkflowContext) -> None:
        """Interruptible sleep so abort/budget checks stay responsive."""
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            ctx.checkAborted()
            time.sleep(min(0.25, deadline - time.monotonic()))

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
