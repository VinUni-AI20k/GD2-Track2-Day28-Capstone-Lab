"""Client phía agent-api cho Gateway: lấy tool qua LiteLLM /mcp, gọi tool, ký chữ ký duyệt, gọi research-agent (A2A).

Cách dùng trong agent-api (mỗi request chat):

    session = GatewaySession(user_jwt=token, sub=claims["sub"], role=claims["role"])
    tools = await session.langchain_tools(write_handler=hitl_create_credit_request)  # + run_python, ask_research_agent
    ... agent chạy ...
    tool_calls, denied_tools = session.called, session.denied      # tên ngắn, đưa thẳng vào JSON trả về

Quy ước (khớp scripts/check_tools.py, đã chạy được trên stack thật):
  * Xác thực với LiteLLM bằng virtual key AGENT_LLM_KEY; JWT của NGƯỜI DÙNG đi qua header
    `x-mcp-<server>-authorization` và từng MCP server tự verify lại (hai lớp phân quyền).
  * LiteLLM đặt tên tool `<server>-<tool>` (data-read_crm); ở đây bỏ tiền tố thành tên ngắn.
  * Tool bị cấm theo vai trò KHÔNG được ẩn: trả "TỪ CHỐI: ..." để mô hình biết lý do, và đếm metric.
  * `create_credit_request` bắt buộc có chữ ký duyệt (`sign_approval`), chỉ tạo SAU khi người duyệt đồng ý.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import time
from dataclasses import dataclass, field

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client
from prometheus_client import Counter

from auth import ALL as VALID_ROLES, ROLES, signature  # ROLES: tool -> vai trò; ALL: tập vai trò hợp lệ

SERVERS = ("data", "knowledge", "actions")
TOOL_TTL = 300            # giây: cache danh sách tool theo vai trò
MAX_RESULT_CHARS = 6000   # cắt kết quả tool trước khi đưa cho mô hình
WRITE_TOOLS = {"create_credit_request"}

# Tên metric cố định theo docs/API-SPEC.md: chỉ định nghĩa MỘT lần ở đây, agent-api import chứ đừng khai báo lại.
TOOL_DENIED = Counter("day28_agent_tool_denied_total", "Tool bị từ chối theo vai trò", ["tool", "role"])

sign_approval = signature  # (sub, account_id, requested_vnd, reason, idempotency_key) -> hex HMAC


def _env(name: str, default: str | None = None) -> str:
    value = os.environ.get(name, default)
    if value is None:
        raise RuntimeError(f"thiếu biến môi trường {name}")
    return value


def short_name(full: str) -> str:
    """`data-read_crm` -> `read_crm`; tên không có tiền tố máy chủ giữ nguyên."""
    head, sep, tail = full.partition("-")
    return tail if sep and head in SERVERS else full


def parse_result(res) -> object:
    """Kết quả MCP -> đối tượng Python. list trả về là nhiều khối text JSON (hoặc structuredContent['result'])."""
    structured = getattr(res, "structuredContent", None)
    if isinstance(structured, dict):
        return structured["result"] if set(structured) == {"result"} else structured
    items = []
    for block in res.content:
        text = getattr(block, "text", None)
        if text is None:
            continue
        try:
            items.append(json.loads(text))
        except ValueError:
            items.append(text)
    if len(items) == 1:
        return items[0]
    return items


def idempotency_key(thread_key: str, account_id: str, requested_vnd: int, reason: str) -> str:
    """Khóa ổn định theo Ý ĐỊNH (không theo lần gọi): gửi lại cùng yêu cầu -> cùng khóa -> replay, không tạo thêm."""
    raw = json.dumps([thread_key, account_id, int(requested_vnd), reason.strip()], ensure_ascii=False)
    return "ik-" + hashlib.sha256(raw.encode()).hexdigest()[:32]


def validate_credit_args(args: dict) -> str | None:
    """Kiểm tham số TRƯỚC khi hỏi người duyệt. Trả None nếu hợp lệ, hoặc chuỗi lỗi cho mô hình."""
    account_id, amount, reason = args.get("account_id"), args.get("requested_vnd"), (args.get("reason") or "").strip()
    if not isinstance(account_id, str) or not re.fullmatch(r"C-\d+", account_id):
        return "THAM SỐ KHÔNG HỢP LỆ: account_id phải có dạng C-<số> do người dùng nêu rõ."
    if isinstance(amount, bool) or not isinstance(amount, int) or not 0 < amount <= 5_000_000_000:
        return "THAM SỐ KHÔNG HỢP LỆ: requested_vnd phải là số nguyên VND trong khoảng (0, 5.000.000.000]."
    if not reason or len(reason) > 600:
        return "THAM SỐ KHÔNG HỢP LỆ: cần có lý do (tối đa 600 ký tự)."
    return None


@dataclass
class ToolSpec:
    name: str                # tên ngắn
    full_name: str           # tên theo LiteLLM
    description: str
    schema: dict
    allowed: bool            # vai trò hiện tại có được dùng không


_cache: dict[str, tuple[float, list[ToolSpec]]] = {}


def clear_cache() -> None:
    _cache.clear()


class _Remote:
    """Kết nối MCP qua LiteLLM. Tách riêng để kiểm thử thay thế được."""

    def __init__(self, user_jwt: str):
        bearer = "Bearer " + user_jwt
        self.url = os.environ.get("LITELLM_MCP_URL", "http://litellm:4000/mcp/")
        self.headers = {"Authorization": "Bearer " + _env("AGENT_LLM_KEY"),
                        **{f"x-mcp-{s}-authorization": bearer for s in SERVERS}}

    async def _run(self, fn):
        async with streamablehttp_client(self.url, headers=self.headers) as (read, write, _):
            async with ClientSession(read, write) as session:
                await session.initialize()
                return await fn(session)

    async def list_tools(self):
        return (await self._run(lambda s: s.list_tools())).tools

    async def call_tool(self, name: str, args: dict):
        return await self._run(lambda s: s.call_tool(name, args))


@dataclass
class GatewaySession:
    user_jwt: str
    sub: str
    role: str
    called: list[str] = field(default_factory=list)   # tên ngắn, theo thứ tự gọi (có thể trùng; agent-api tự bỏ trùng nếu cần)
    denied: list[str] = field(default_factory=list)
    _remote: object = None

    def __post_init__(self):
        if self.role not in VALID_ROLES:
            raise ValueError(f"vai trò không hợp lệ: {self.role}")
        self._remote = self._remote or _Remote(self.user_jwt)

    # ---- danh sách tool ----
    async def tools(self) -> list[ToolSpec]:
        hit = _cache.get(self.role)
        if hit and time.monotonic() - hit[0] < TOOL_TTL:
            return hit[1]
        specs = []
        for t in await self._remote.list_tools():
            name = short_name(t.name)
            if name not in ROLES:
                continue  # tool lạ: không đưa cho mô hình
            specs.append(ToolSpec(name, t.name, t.description or "", dict(t.inputSchema or {}),
                                  allowed=self.role in ROLES[name]))
        _cache[self.role] = (time.monotonic(), specs)
        return specs

    # ---- gọi tool ----
    async def call(self, name: str, args: dict, *, approved: bool = False) -> str:
        """Gọi một tool bằng tên ngắn. Luôn trả chuỗi cho mô hình (lỗi cũng là chuỗi, không ném)."""
        if name not in ROLES:
            return f"LỖI: công cụ '{name}' không tồn tại."
        if self.role not in ROLES[name]:
            TOOL_DENIED.labels(name, self.role).inc()
            self.denied.append(name)
            return f"TỪ CHỐI: vai trò '{self.role}' không được dùng công cụ '{name}'."
        spec = next((s for s in await self.tools() if s.name == name), None)
        if spec is None:
            return f"LỖI: công cụ '{name}' hiện không khả dụng qua gateway."
        args = {k: v for k, v in (args or {}).items() if k != "approval"}  # mô hình không được tự đặt chữ ký
        if name in WRITE_TOOLS:
            if not approved:
                return "CẦN DUYỆT: hành động ghi chỉ thực hiện sau khi người có quyền đồng ý."
            err = validate_credit_args(args)
            if err:
                return err
            args["approval"] = sign_approval(self.sub, args["account_id"], args["requested_vnd"],
                                             args["reason"], args["idempotency_key"])
        self.called.append(name)
        try:
            res = await self._remote.call_tool(spec.full_name, args)
        except Exception as exc:  # mạng/giao thức: báo thật, không bịa
            return f"LỖI KẾT NỐI CÔNG CỤ {name}: {type(exc).__name__}"
        text = json.dumps(parse_result(res), ensure_ascii=False, default=str)
        if res.isError:
            return f"LỖI CÔNG CỤ {name}: {text[:500]}"
        return text if len(text) <= MAX_RESULT_CHARS else text[:MAX_RESULT_CHARS] + "…[đã cắt]"

    async def create_credit_request(self, account_id: str, requested_vnd: int, reason: str, idempotency_key: str) -> str:
        """Gọi SAU khi người duyệt đồng ý (agent-api đã xác nhận vai trò analyst/admin ở /chat/resume)."""
        return await self.call("create_credit_request", dict(
            account_id=account_id, requested_vnd=requested_vnd, reason=reason, idempotency_key=idempotency_key),
            approved=True)

    # ---- LangChain ----
    async def langchain_tools(self, write_handler=None):
        """StructuredTool cho `create_agent`. Tool ghi KHÔNG lộ tham số `approval`; `write_handler(args)` (async)
        là nơi agent-api làm interrupt/duyệt người rồi gọi `create_credit_request`. Thiếu handler -> trả CẦN DUYỆT."""
        from langchain_core.tools import StructuredTool
        out = []
        for spec in await self.tools():
            schema = json.loads(json.dumps(spec.schema))
            schema.get("properties", {}).pop("approval", None)
            if "required" in schema:
                schema["required"] = [r for r in schema["required"] if r != "approval"]
            if spec.name in WRITE_TOOLS and write_handler is not None:
                async def run(_h=write_handler, **kw):
                    return await _h(kw)
            else:
                async def run(_n=spec.name, **kw):
                    return await self.call(_n, kw)
            out.append(StructuredTool.from_function(
                coroutine=run, name=spec.name, args_schema=schema,
                description=spec.description + ("" if spec.allowed else f" [Vai trò '{self.role}' không được dùng công cụ này]")))
        return out


# ---------------------------------------------------------------- A2A (research-agent)
_TERMINAL = {"completed", "failed", "canceled", "rejected"}


async def ask_research_agent(question: str, timeout: float = 150.0) -> dict:
    """Gửi câu hỏi cho research-agent qua A2A. Trả {state, answer, sources[], error}. Không ném lỗi mạng."""
    base = os.environ.get("RESEARCH_AGENT_URL", "http://research-agent:8000")
    headers = {"Authorization": "Bearer " + _env("A2A_TOKEN")}

    def rpc(method, params, i):
        return {"jsonrpc": "2.0", "id": i, "method": method, "params": params}
    deadline = time.monotonic() + timeout
    try:
        async with httpx.AsyncClient(timeout=timeout, headers=headers) as client:
            msg = {"message": {"role": "user", "messageId": "ag-" + hashlib.md5(question.encode()).hexdigest()[:12] + str(int(time.time())),
                               "parts": [{"kind": "text", "text": question}]}}
            body = (await client.post(base + "/", json=rpc("message/send", msg, 1))).json()
            task = body.get("result", {})
            while task.get("status", {}).get("state") not in _TERMINAL and time.monotonic() < deadline and task.get("id"):
                await asyncio.sleep(1.5)
                task = (await client.post(base + "/", json=rpc("tasks/get", {"id": task["id"]}, 2))).json().get("result", {})
    except (httpx.HTTPError, ValueError) as exc:
        return {"state": "failed", "answer": "", "sources": [], "error": f"không gọi được research-agent: {type(exc).__name__}"}
    state = task.get("status", {}).get("state", "unknown")
    arts = {a.get("name"): a["parts"][0].get("text", "") for a in task.get("artifacts", []) if a.get("parts")}
    error = ""
    if state != "completed":
        parts = (task.get("status", {}).get("message") or {}).get("parts") or [{}]
        error = parts[0].get("text") or str(body.get("error", ""))[:200] or f"trạng thái {state}"
    return {"state": state, "answer": arts.get("answer", ""),
            "sources": [s for s in arts.get("sources", "").splitlines() if s], "error": error}


async def ask_research_tool(session: GatewaySession, question: str) -> str:
    """Bao ask_research_agent thành tool của agent: kiểm vai trò (analyst/admin) như các tool khác."""
    if session.role not in ROLES["ask_research_agent"]:
        TOOL_DENIED.labels("ask_research_agent", session.role).inc()
        session.denied.append("ask_research_agent")
        return f"TỪ CHỐI: vai trò '{session.role}' không được dùng công cụ 'ask_research_agent'."
    session.called.append("ask_research_agent")
    result = await ask_research_agent(question)
    if result["state"] != "completed":
        return f"LỖI research-agent ({result['state']}): {result['error']}"
    return json.dumps({"answer": result["answer"], "sources": result["sources"]}, ensure_ascii=False)
