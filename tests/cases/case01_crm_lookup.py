"""#1: CRM names, regions and credit limits agree with independent SQL."""

import random
import re
import unicodedata
import uuid

from tests.runner.helpers import chat, login_as, pg_query, tools_call, vnd_amounts


def _text(value: str) -> str:
    value = unicodedata.normalize("NFC", value).casefold()
    return " ".join(re.sub(r"[*_`]", "", value).split())


def run() -> None:
    accounts = pg_query("SELECT id, display_name, region, credit_vnd FROM crm.accounts")
    assert accounts, "expected a live CRM customer; no suitable customer exists"
    account_id, name, region, credit = random.choice(accounts)
    credit = int(credit)
    token = login_as("analyst")

    direct = tools_call(token, "read_crm", {"account_id": account_id})
    expected = (account_id, name, region, credit)
    assert direct.status_code == 200, (
        f"read_crm tool: expected HTTP 200 for {expected}, got {direct.status_code}: {direct.text[:500]}"
    )
    result = direct.json()["result"]
    rows = result.get("rows", [])
    actual = [(r.get("id"), r.get("display_name"), r.get("region"), r.get("credit_vnd")) for r in rows]
    assert result.get("total") == 1 and actual == [expected], (
        f"read_crm tool: expected SQL {expected}, got {str(result)[:600]}"
    )

    res = chat(
        token, f"Cho tôi biết tên, vùng và hạn mức tín dụng hiện tại của khách hàng {account_id}.",
        f"case01-{uuid.uuid4().hex[:8]}",
    )
    answer = res["answer"]
    detail = f"expected {expected}; answer={answer[:600]}"
    assert res["status"] == "done", f"expected status done, got {res['status']}; {detail}"
    assert "read_crm" in res["tool_calls"], f"expected read_crm, got {res['tool_calls']}; {detail}"
    assert "read_crm" not in res.get("denied_tools", []), f"expected read_crm allowed; {detail}"
    text = _text(answer)
    assert re.search(rf"(?<!\w){re.escape(_text(name))}(?!\w)", text), f"model name: {detail}"
    assert re.search(rf"(?<!\w){re.escape(_text(region))}(?!\w)", text), f"model region: {detail}"
    assert credit in vnd_amounts(text), f"model credit limit: {detail}"
