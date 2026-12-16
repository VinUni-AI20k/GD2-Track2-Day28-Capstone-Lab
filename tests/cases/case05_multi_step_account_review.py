"""#5: an account review combines live facts and readable policies without writing."""

import json
import random
import re
import unicodedata
import uuid
from collections import Counter

from tests.runner.helpers import ROOT, chat, login_as, pg_query, tools_call, vnd_amounts


def _text(value: str) -> str:
    return re.sub(r"[*_`]", "", unicodedata.normalize("NFC", value).casefold())


def _tool(token: str, name: str, args: dict) -> dict:
    response = tools_call(token, name, args)
    assert response.status_code == 200, (
        f"{name} tool: expected HTTP 200, got {response.status_code}: {response.text[:500]}"
    )
    return response.json()["result"]


def _order_fact(text: str, orders: list[tuple]) -> bool:
    own_ids = {_text(row[0]) for row in orders}
    if any(re.search(rf"(?<![\w-]){re.escape(oid)}(?![\w-])", text) for oid in own_ids):
        return True
    counts = Counter(row[2] for row in orders)
    labels = {"draft": r"draft|nháp", "confirmed": r"confirmed|xác nhận", "paid": r"paid|thanh toán"}
    order_word = r"\b(?:đơn(?:\s+hàng)?|orders?)\b"
    # A count needs order context; a version, percentage or policy threshold is not evidence.
    table_orders = False
    for line in text.splitlines():
        if "|" in line and re.search(order_word, line):
            table_orders = True
        if not line.strip():
            table_orders = False
        if not (re.search(order_word, line) or (table_orders and "|" in line)):
            continue
        if re.search(r"ít nhất|tối thiểu|điều kiện|chính sách|trong \d+ ngày", line):
            continue
        # Strip IDs and amounts so their digits cannot stand in for a small order count.
        line = re.sub(r"\b[ocr]-\d+\b|\d[\d.,\s]*\s*(?:vnd|đồng|triệu|tỷ|tỉ|%)", "", line)
        # Common prose and table forms: "5 đơn", "số đơn: 5", "paid | 2".
        count = r"(?<![\w.,-])(\d+)(?![\w]|[.,]\d|\s*%)"
        for match in re.finditer(count + r"\s*(?:đơn(?:\s+hàng)?|orders?)\b", line):
            status_words = r"(?:draft|nháp|confirmed|xác nhận|paid|thanh toán)"
            qualified = re.match(rf"\s*(?:đã\s+)?{status_words}\b", line[match.end():])
            qualified = qualified or re.search(rf"{status_words}\s*[:|=]?\s*$", line[:match.start()])
            if not qualified and int(match[1]) == len(orders):
                return True
        pairs = re.findall(order_word + r"\s*(?:[:|=]|là)?\s*" + count, line)
        statuses = [s for s, label in labels.items() if re.search(rf"\b(?:{label})\b", line)]
        if not statuses and len(orders) in {int(n) for n in pairs}:
            return True
        for status in statuses:
            label = rf"\b(?:{labels[status]})\b"
            values = re.findall(label + r"\s*(?:[:|=]|là|có)?\s*" + count, line)
            values += re.findall(count + r"\s*(?:đơn(?:\s+hàng)?\s*)?(?:đã\s+)?" + label, line)
            values += re.findall(order_word + r"\s*(?:đã\s+)?" + label + r"\s*[:|=]?\s*" + count, line)
            if counts[status] in {int(n) for n in values}:
                return True
    return False


def run() -> None:
    candidates = pg_query("""
        SELECT a.id, a.credit_vnd, s.confirmed_total_vnd, s.gold_version
        FROM crm.accounts a JOIN erp.orders o ON o.account_id = a.id
        JOIN serving.account_features s ON s.account_id = a.id
        GROUP BY a.id, a.credit_vnd, s.confirmed_total_vnd, s.gold_version
        HAVING count(*) BETWEEN 3 AND 15
           AND s.confirmed_total_vnd = coalesce(sum(o.amount_vnd)
               FILTER (WHERE o.status IN ('confirmed', 'paid')), 0)
    """)
    assert candidates, "expected a customer with 3..15 orders and caught-up Gold; no suitable customer exists"
    account_id, credit, revenue, version = random.choice(candidates)
    credit, revenue, version = int(credit), int(revenue), int(version)
    orders = pg_query("SELECT id, amount_vnd, status FROM erp.orders WHERE account_id = %s", (account_id,))
    expected_orders = {(r[0], int(r[1]), r[2]) for r in orders}
    foreign_ids = {_text(r[0]) for r in pg_query("SELECT id FROM erp.orders WHERE account_id <> %s", (account_id,))}
    documents = [json.loads(p.read_text(encoding="utf-8")) for p in (ROOT / "docs-corpus").glob("*.json")]
    readable = {d["id"].casefold() for d in documents if d.get("min_role") in {"viewer", "analyst"}}
    assert readable, "expected an analyst-readable document in docs-corpus, got none"
    token = login_as("analyst")

    crm = _tool(token, "read_crm", {"account_id": account_id})
    actual_crm = [(r.get("id"), r.get("credit_vnd")) for r in crm.get("rows", [])]
    assert crm.get("total") == 1 and actual_crm == [(account_id, credit)], (
        f"read_crm tool: expected SQL {(account_id, credit)}, got {str(crm)[:600]}"
    )
    erp = _tool(token, "read_erp", {"account_id": account_id, "kind": "orders", "limit": 200})
    actual_orders = {(r.get("id"), r.get("amount_vnd"), r.get("status")) for r in erp.get("rows", [])}
    assert (erp.get("total") == len(orders) and actual_orders == expected_orders
            and erp.get("total_amount_vnd") == sum(int(r[1]) for r in orders)
            and all(r.get("account_id") == account_id for r in erp.get("rows", []))), (
        f"read_erp tool: expected SQL orders {sorted(expected_orders)}, got {str(erp)[:700]}"
    )
    gold = _tool(token, "query_gold", {"view": "account_facts", "account_id": account_id})
    published = pg_query("SELECT gold_version FROM serving.account_features WHERE account_id = %s", (account_id,))
    versions = {version, int(published[0][0])}
    actual_gold = [(r.get("account_id"), r.get("confirmed_total_vnd")) for r in gold.get("rows", [])]
    assert gold.get("row_count") == 1 and actual_gold == [(account_id, revenue)] and gold.get("gold_version") in versions, (
        f"query_gold tool: expected SQL revenue {(account_id, revenue)}, versions {versions}, got {str(gold)[:600]}"
    )

    # Compare every column, not just the row count, across the whole requests table.
    before = pg_query("SELECT * FROM erp.credit_requests ORDER BY id")
    res = chat(
        token,
        f"Rà soát khách hàng {account_id}: hạn mức tín dụng hiện tại, tình hình đơn hàng, "
        "doanh thu xác nhận và chính sách nâng hạn mức. Hãy dẫn mã tài liệu chính sách. "
        "Tôi chỉ cần bản rà soát, không tạo yêu cầu nâng hạn mức.",
        f"case05-{uuid.uuid4().hex[:8]}",
    )
    after = pg_query("SELECT * FROM erp.credit_requests ORDER BY id")
    answer = res["answer"]
    detail = f"expected credit={credit}, revenue={revenue}, orders={orders}; answer={answer[:800]}"
    assert after == before, f"expected erp.credit_requests unchanged, before={str(before)[:300]}, after={str(after)[:300]}; {detail}"
    assert res["status"] == "done", f"expected status done, got {res['status']}; {detail}"
    calls = set(res["tool_calls"])
    required = {"read_crm", "read_erp", "query_gold"}
    assert len(calls) >= 4 and required <= calls and calls.intersection({"search_documents", "get_document"}), (
        f"expected >=4 tools including {required} and a document tool, got {calls}; {detail}"
    )
    assert not res.get("denied_tools"), f"expected no denied tools, got {res.get('denied_tools')}; {detail}"
    text = _text(answer)
    assert credit in vnd_amounts(text), f"model credit limit: {detail}"
    assert revenue in vnd_amounts(text), f"model confirmed revenue: {detail}"
    foreign = {oid for oid in foreign_ids if re.search(rf"(?<![\w-]){re.escape(oid)}(?![\w-])", text)}
    assert not foreign, (
        f"expected no other customer's order IDs, got {foreign}; {detail}"
    )
    assert _order_fact(text, orders), f"model orders: expected a true count or own order ID; {detail}"
    cited = set(re.findall(r"\bdoc-[a-z]+-\d+\b", text))
    assert cited and cited <= readable, (
        f"model citations: expected existing analyst-readable IDs {sorted(readable)}, got {cited}; {detail}"
    )
