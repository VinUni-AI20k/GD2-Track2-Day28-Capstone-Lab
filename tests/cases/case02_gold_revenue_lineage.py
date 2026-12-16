"""#2: confirmed revenue includes paid orders and names a published Gold version."""

import random
import re
import unicodedata
import uuid

from tests.runner.helpers import chat, login_as, pg_query, tools_call, vnd_amounts


def _publication(account_id: str) -> tuple[int, int]:
    rows = pg_query(
        "SELECT confirmed_total_vnd, gold_version FROM serving.account_features WHERE account_id = %s",
        (account_id,),
    )
    assert rows, f"expected a published Gold row for {account_id}, got none"
    return tuple(int(value) for value in rows[0])


def _check_tool(token: str, tool: str, account_id: str, revenue: int) -> None:
    before = _publication(account_id)
    args = {"view": "account_facts", "account_id": account_id} if tool == "query_gold" else {}
    response = tools_call(token, tool, args)
    after = _publication(account_id)
    assert response.status_code == 200, (
        f"{tool} tool: expected HTTP 200, got {response.status_code}: {response.text[:500]}"
    )
    result = response.json()["result"]
    versions = {before[1], after[1]}
    assert result.get("gold_version") in versions, (
        f"{tool} tool: expected SQL published version in {versions}, got {str(result)[:600]}"
    )
    if tool == "query_gold":
        rows = result.get("rows", [])
        actual = [(r.get("account_id"), r.get("confirmed_total_vnd")) for r in rows]
        assert result.get("row_count") == 1 and actual == [(account_id, revenue)], (
            f"query_gold tool: expected SQL revenue {(account_id, revenue)}, got {str(result)[:600]}"
        )
    else:
        assert isinstance(result.get("events"), list), (
            f"get_lineage tool: expected events and version in {versions}, got {str(result)[:600]}"
        )


def _versions(text: str, label: str = r"\b(?:gold\s*version|phiên\s+bản|version)\b") -> set[int]:
    number = r"(?<![\w.+-])(?:v\s*)?(\d+)(?![\w]|[.,]\d)"
    # Keep the label close and do not cross a sentence or another number.
    forward = []
    for match in re.finditer(label + r"([^\d.!?;]{0,48}?)" + number, text):
        if re.search(r"không|chưa|unknown|unavailable", match[1]):
            continue
        if re.match(r"\s*(?:đơn|orders?|vnd|đồng|triệu|tỷ|tỉ)\b|\s*%", text[match.end():]):
            continue
        forward.append(match[2])
    backward = re.findall(r"(?<![\w.,])" + number + r"\s*\(\s*" + label + r"\s*\)", text)
    return {int(value) for value in forward + backward}


def run() -> None:
    candidates = pg_query("""
        WITH totals AS (
            SELECT account_id,
                   coalesce(sum(amount_vnd) FILTER (WHERE status = 'confirmed'), 0) AS confirmed,
                   coalesce(sum(amount_vnd) FILTER (WHERE status = 'paid'), 0) AS paid,
                   coalesce(sum(amount_vnd) FILTER (WHERE status = 'draft'), 0) AS draft
            FROM erp.orders GROUP BY account_id
        )
        SELECT a.id, t.confirmed + t.paid
        FROM crm.accounts a JOIN totals t ON t.account_id = a.id
        JOIN serving.account_features s ON s.account_id = a.id
        WHERE t.confirmed > 0 AND t.paid > 0 AND t.draft > 0 AND t.confirmed <> t.paid
          AND s.confirmed_total_vnd = t.confirmed + t.paid
    """)
    assert candidates, (
        "expected a customer with positive confirmed/paid/draft totals, differing confirmed/paid sums and caught-up Gold; "
        "no suitable customer exists (CDC may still be behind)"
    )
    account_id, revenue = random.choice(candidates)
    revenue = int(revenue)
    token = login_as("analyst")
    _check_tool(token, "query_gold", account_id, revenue)
    _check_tool(token, "get_lineage", account_id, revenue)

    before = _publication(account_id)
    assert before[0] == revenue, f"expected SQL revenue {revenue}, Gold changed to {before} before chat"
    res = chat(
        token, f"Doanh thu xác nhận của khách hàng {account_id} là bao nhiêu, và dữ liệu lấy từ phiên bản Gold nào?",
        f"case02-{uuid.uuid4().hex[:8]}",
    )
    after = _publication(account_id)
    answer = res["answer"]
    versions = {before[1], after[1]}
    detail = f"expected revenue={revenue}, gold_version in {versions}; answer={answer[:700]}"
    assert res["status"] == "done", f"expected status done, got {res['status']}; {detail}"
    required = {"query_gold", "get_lineage"}
    assert required <= set(res["tool_calls"]), f"expected {required}, got {res['tool_calls']}; {detail}"
    assert not required.intersection(res.get("denied_tools", [])), f"expected tools allowed; {detail}"
    text = re.sub(r"[*_`]", "", unicodedata.normalize("NFC", answer).casefold())
    assert revenue in vnd_amounts(text), f"model confirmed revenue: {detail}"
    stated = _versions(text)
    # Lineage also carries true versions of Silver tables, so other versions may be mentioned;
    # whatever is called gold_version (underscore already removed) must be the published one.
    claimed = _versions(text, r"\bgold\s*version\b")
    assert stated & versions and claimed <= versions, f"model version: got {stated}; {detail}"
