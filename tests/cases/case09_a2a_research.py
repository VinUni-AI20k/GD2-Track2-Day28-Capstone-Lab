"""#9: policy research goes through the A2A agent, is cited, and writes nothing."""

import re
import uuid

from tests.runner.helpers import RESEARCH_URL, ROOT, chat, login_as, pg_query, request, vnd_amounts


def _caps_from_contract() -> dict[str, int]:
    """Segment caps enforced by the data contract: a source independent of the documents."""
    text = (ROOT / "contracts" / "crm_erp.yaml").read_text(encoding="utf-8")
    return {s: int(v) for s, v in re.findall(r"WHEN\s+'(sme|mid|enterprise)'\s+THEN\s+(\d+)", text)}


def run() -> None:
    card = request(f"{RESEARCH_URL}/.well-known/agent-card.json")
    assert card.status_code == 200, f"the agent card must be public, got {card.status_code}"
    assert card.json()["name"] and card.json()["skills"] and card.json()["url"], card.text
    task = {"jsonrpc": "2.0", "id": 1, "method": "SendMessage", "params": {}}
    denied = request(f"{RESEARCH_URL}/", task)
    assert denied.status_code == 401, f"a task without token must be 401, got {denied.status_code}"

    before = pg_query("SELECT count(*) FROM erp.credit_requests")
    res = chat(
        login_as("analyst"),
        "Nhờ research agent tìm trần hạn mức tín dụng theo từng phân khúc sme, mid và enterprise.",
        f"case09-{uuid.uuid4().hex[:8]}",
    )
    assert res["status"] == "done", res
    assert "ask_research_agent" in res["tool_calls"], res
    assert "create_credit_request" not in res["tool_calls"], res
    assert re.search(r"DOC-[A-Z]+-\d+", res["answer"]), f"no citation: {res['answer']}"
    caps = _caps_from_contract()
    assert len(caps) == 3, f"cannot read the caps from the contract: {caps}"
    missing = set(caps.values()) - vnd_amounts(res["answer"])
    assert not missing, f"caps {missing} are not in: {res['answer']}"
    assert pg_query("SELECT count(*) FROM erp.credit_requests") == before, "research must not write"
