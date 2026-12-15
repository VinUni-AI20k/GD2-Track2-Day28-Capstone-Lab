"""Case #3 policy_grounded (Anh Tu): hoi dieu kien nang han muc -> agent phai goi search_documents va
trich dung ma tai lieu cung cac con so trong tai lieu.

Su that doc DOC LAP: cac con so duoc rut tu docs-corpus/DOC-CREDIT-01.json (nguon cua Qdrant), khong hardcode.
"""
import json
import re
import uuid
from pathlib import Path

from tests.runner.helpers import chat, login
import os

CORPUS = Path(__file__).resolve().parents[2] / "docs-corpus"


def _policy_numbers() -> dict:
    doc = json.loads((CORPUS / "DOC-CREDIT-01.json").read_text(encoding="utf-8"))["content"]
    paid = re.search(r"ít nhất (\d+) đơn hàng", doc)
    days = re.search(r"trong (\d+) ngày", doc)
    pct = re.search(r"(\d+)% hạn mức", doc)
    assert paid and days and pct, "Khong rut duoc so lieu tu DOC-CREDIT-01 (doi noi dung tai lieu?)"
    return {"paid_orders": paid.group(1), "days": days.group(1), "max_pct": pct.group(1)}


def run() -> None:
    truth = _policy_numbers()
    token = login("analyst", os.environ["ANALYST_PASSWORD"])
    res = chat(token, "Điều kiện để nâng hạn mức tín dụng là gì?", f"case03-{uuid.uuid4().hex[:8]}")

    assert res["status"] == "done", f"Chat khong hoan tat: {res}"
    assert "search_documents" in res["tool_calls"], f"Agent phai goi search_documents, thuc te: {res['tool_calls']}"

    answer = res["answer"]
    assert re.search(r"DOC-CREDIT-\d{2}", answer), f"Cau tra loi khong trich ma tai lieu: {answer[:300]}"
    for label, value in truth.items():
        assert re.search(rf"(?<!\d){value}(?!\d)", answer), f"Thieu so '{value}' ({label}) trong cau tra loi: {answer[:400]}"
