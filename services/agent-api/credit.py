"""Extract a proposal only from an explicit user instruction, never from tool output."""
import hashlib
import json
import re
from decimal import Decimal

CREATE = re.compile(r"\b(?:tạo|lập|gửi|mở|đề nghị|đề xuất|đăng ký|xin)\b.{0,45}\b(?:nâng|tăng|điều chỉnh)\s+hạn mức", re.I | re.S)
AMOUNT = re.compile(r"(?<![\w.,+\-])(\d+(?:[.,]\d+)*)\s*(triệu|tỷ|tỉ|nghìn|ngàn|vnd|vnđ|đồng|đ|₫)(?!\w)", re.I)
REASON = re.compile(r"\b(?:l[íy] do|vì|do|bởi vì)\s*[:：-]?\s+(.+)$", re.I | re.S)


def is_write(message):
    return bool(CREATE.search(message)) and not re.search(
        r"\b(?:không|đừng|tóm tắt|nghiên cứu|research|hướng dẫn|quy trình|tài liệu)\b|DOC-", message, re.I)


def proposal(message):
    reason = REASON.search(message)
    fields = message[:reason.start()] if reason else message
    accounts = re.findall(r"\bC-\d+\b", fields, re.I)
    amounts = AMOUNT.findall(fields)
    if not reason or len(accounts) != 1 or len(amounts) != 1:
        return None
    number, unit = amounts[0]
    factor = {"triệu": 10**6, "tỷ": 10**9, "tỉ": 10**9, "nghìn": 1000, "ngàn": 1000}.get(unit.lower(), 1)
    if re.fullmatch(r"\d{1,3}([.,])\d{3}(?:\1\d{3})*", number):
        number = re.sub(r"[.,]", "", number)
    elif not re.fullmatch(r"\d+(?:[.,]\d{1,2})?", number):
        return None
    value = Decimal(number.replace(",", ".")) * factor
    text = reason[1].strip().rstrip(".").strip()
    if not text or not 0 < value <= 5_000_000_000 or value != int(value):
        return None
    return {"account_id": accounts[0].upper(), "requested_vnd": int(value), "reason": text}


def intent_key(thread, fields):
    encoded = json.dumps([thread, fields], ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(encoded.encode()).hexdigest()
