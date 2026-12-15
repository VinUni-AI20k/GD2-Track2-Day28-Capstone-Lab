#!/usr/bin/env python3
"""Generate the CP2 source dataset and its PostgreSQL bootstrap script."""

import argparse
import csv
import json
import random
from collections.abc import Sequence
from datetime import datetime, timedelta, timezone
from itertools import product
from pathlib import Path
from typing import NamedTuple, TextIO


MILLION = 1_000_000
REFERENCE_TIME = datetime(2026, 12, 15, 0, 0, tzinfo=timezone.utc)
REGIONS = (
    "Tây Bắc",
    "Đông Bắc",
    "Đồng bằng sông Hồng",
    "Bắc Trung Bộ",
    "Duyên hải Nam Trung Bộ",
    "Tây Nguyên",
    "Đông Nam Bộ",
    "Đồng bằng sông Cửu Long",
)
CREDIT_CAPS_MILLIONS = {"sme": 400, "mid": 2_000, "enterprise": 10_000}
INITIAL_CREDIT_RANGES_MILLIONS = {
    "sme": range(60, 351, 5),
    "mid": range(420, 1_751, 10),
    "enterprise": range(2_100, 9_401, 50),
}
BRAND_PREFIXES = (
    "An", "Bách", "Bảo", "Bình", "Đan", "Đông", "Gia", "Hải", "Hòa", "Khánh",
    "Kim", "Lam", "Liên", "Minh", "Nam", "Phú", "Quang", "Tân", "Thanh", "Vạn",
)
BRAND_SUFFIXES = (
    "Châu", "Điền", "Giang", "Hiệp", "Khê", "Lâm", "Lộc", "Mộc", "Nghi",
    "Nguyên", "Phong", "Phúc", "Sơn", "Thịnh", "Vân", "Việt",
)
INDUSTRIES = (
    "Bao bì", "Cơ khí", "Dệt may", "Điện lạnh", "Giao nhận", "Gỗ nội thất",
    "Nông sản", "Thực phẩm", "Thiết bị điện", "Vật liệu xây dựng",
    "Vận tải", "Vật tư nông nghiệp",
)
REQUEST_REASONS = (
    "Tăng nhập hàng để đáp ứng đơn đặt trước mùa Tết.",
    "Bổ sung nguyên liệu cho hợp đồng cung ứng quý tới.",
    "Mở thêm điểm phân phối và cần dự trữ hàng ban đầu.",
    "Nhập linh kiện cho một đơn hàng sản xuất theo lô.",
    "Cần thêm hạn mức trong thời gian chờ đối tác thanh toán.",
    "Gom đơn nhập vật tư để hưởng chiết khấu theo sản lượng.",
    "Chuẩn bị hàng tồn kho cho chương trình bán hàng cuối quý.",
    "Mở rộng chủng loại hàng tại kho trung chuyển.",
)


class Account(NamedTuple):
    id: str
    display_name: str
    region: str
    segment: str
    status: str
    credit_vnd: int
    updated_at: str


class Order(NamedTuple):
    id: str
    account_id: str
    amount_vnd: int
    status: str
    updated_at: str


class CreditRequest(NamedTuple):
    id: str
    account_id: str
    requested_vnd: int
    reason: str
    status: str
    idempotency_key: str
    updated_at: str


def timestamp(rng: random.Random, min_days: int, max_days: int) -> str:
    elapsed = timedelta(days=rng.randint(min_days, max_days), minutes=rng.randrange(1_440))
    return (REFERENCE_TIME - elapsed).isoformat()


def build_accounts(rng: random.Random) -> list[Account]:
    regions = list(REGIONS) * 30
    segments = ["sme"] * 144 + ["mid"] * 72 + ["enterprise"] * 24
    rng.shuffle(regions)
    rng.shuffle(segments)
    brands = rng.sample(list(product(BRAND_PREFIXES, BRAND_SUFFIXES)), len(regions))
    accounts = []
    for number, ((prefix, suffix), region, segment) in enumerate(
        zip(brands, regions, segments, strict=True), start=1001
    ):
        company_type = "TNHH" if segment == "sme" else "Cổ phần"
        industry = rng.choice(INDUSTRIES)
        (status,) = rng.choices(("active", "paused", "pending"), weights=(87, 8, 5))
        accounts.append(Account(
            id=f"C-{number}",
            display_name=f"Công ty {company_type} {industry} {prefix} {suffix}",
            region=region,
            segment=segment,
            status=status,
            credit_vnd=rng.choice(INITIAL_CREDIT_RANGES_MILLIONS[segment]) * MILLION,
            updated_at=timestamp(rng, 0, 240),
        ))
    return accounts


def build_orders(rng: random.Random, accounts: list[Account]) -> list[Order]:
    segment_weight = {"sme": 2, "mid": 4, "enterprise": 7}
    activity_weight = {"active": 4, "paused": 2, "pending": 1}
    status_weights = {"active": (10, 26, 64), "paused": (18, 24, 58), "pending": (75, 22, 3)}
    weights = [segment_weight[a.segment] * activity_weight[a.status] for a in accounts]
    buyers = accounts * 5 + rng.choices(accounts, weights=weights, k=2_400 - 5 * len(accounts))
    rng.shuffle(buyers)
    orders = []
    for number, account in enumerate(buyers, start=10_001):
        (status,) = rng.choices(("draft", "confirmed", "paid"), weights=status_weights[account.status])
        amount = rng.randint(3, account.credit_vnd // MILLION * 35 // 100) * MILLION
        orders.append(Order(
            id=f"O-{number}",
            account_id=account.id,
            amount_vnd=amount,
            status=status,
            updated_at=timestamp(rng, 0, 365 if status == "paid" else 60),
        ))
    return orders


def build_credit_requests(rng: random.Random, accounts: list[Account]) -> list[CreditRequest]:
    activity_weight = {"active": 8, "paused": 2, "pending": 1}
    weights = [activity_weight[account.status] for account in accounts]
    applicants = rng.choices(accounts, weights=weights, k=320)
    requests = []
    for number, account in enumerate(applicants, start=100_001):
        (status,) = rng.choices(("submitted", "approved", "rejected"), weights=(26, 55, 19))
        current_limit = account.credit_vnd // MILLION
        if status == "approved":
            requested_limit = rng.randint(current_limit * 80 // 100, current_limit)
            updated_at = timestamp(rng, 31, 300)
        else:
            increase = rng.randint(current_limit * 5 // 100, current_limit * 25 // 100)
            requested_limit = min(current_limit + increase, CREDIT_CAPS_MILLIONS[account.segment])
            updated_at = timestamp(rng, 0, 30) if status == "submitted" else timestamp(rng, 14, 300)
        requests.append(CreditRequest(
            id=f"R-{number}",
            account_id=account.id,
            requested_vnd=requested_limit * MILLION,
            reason=rng.choice(REQUEST_REASONS),
            status=status,
            idempotency_key=f"cp2-seed-credit-request-{number}",
            updated_at=updated_at,
        ))
    return requests


def sql_literal(value: int | str) -> str:
    if isinstance(value, int):
        return str(value)
    return "'" + value.replace("'", "''") + "'"


def write_insert(sql: TextIO, table: str, columns: Sequence[str], rows: Sequence[tuple]) -> None:
    sql.write(f"INSERT INTO {table} ({', '.join(columns)}) VALUES\n")
    sql.write(",\n".join("    (" + ", ".join(map(sql_literal, row)) + ")" for row in rows))
    sql.write(";\n\n")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, required=True, help="Integer seed for the source data")
    parser.add_argument("--output", type=Path, required=True, help="Directory for generated files")
    args = parser.parse_args()

    # Support direct script execution as well as python -m data.generate.
    if __package__:
        from .documents import build_documents
    else:
        from documents import build_documents

    rng = random.Random(args.seed)
    accounts = build_accounts(rng)
    datasets = (
        ("crm.accounts", Account._fields, accounts),
        ("erp.orders", Order._fields, build_orders(rng, accounts)),
        ("erp.credit_requests", CreditRequest._fields, build_credit_requests(rng, accounts)),
    )
    documents = build_documents()

    args.output.mkdir(parents=True, exist_ok=True)
    with (args.output / "seed.sql").open("w", encoding="utf-8", newline="\n") as sql:
        # The marker stays outside the publication's three source tables. Holding
        # the lock before both DDL and the marker read serializes concurrent loads.
        sql.write(r"""\set ON_ERROR_STOP on
BEGIN ISOLATION LEVEL READ COMMITTED;
SET LOCAL client_encoding = 'UTF8';
SET LOCAL standard_conforming_strings = on;
SELECT pg_advisory_xact_lock(2828, 2);
CREATE TABLE IF NOT EXISTS crm._cp2_seed_bootstrap (
    singleton boolean PRIMARY KEY CHECK (singleton),
    seed text NOT NULL
);
""")
        sql.write(f"\\set cp2_seed {args.seed}\n")
        sql.write(r"""SELECT NOT EXISTS (SELECT 1 FROM crm._cp2_seed_bootstrap) AS cp2_needs_bootstrap,
       NOT EXISTS (
           SELECT 1 FROM crm._cp2_seed_bootstrap WHERE seed <> :'cp2_seed'
       ) AS cp2_seed_matches \gset
\if :cp2_seed_matches
\else
    DO $$ BEGIN
        RAISE EXCEPTION 'CP2 data already uses another seed. Use that seed or a fresh Postgres and Kafka stack.';
    END $$;
\endif
\if :cp2_needs_bootstrap
""")
        for table, columns, rows in datasets:
            write_insert(sql, table, columns, rows)
        sql.write(
            "INSERT INTO crm._cp2_seed_bootstrap (singleton, seed) "
            f"VALUES (true, {sql_literal(str(args.seed))});\n"
        )
        sql.write("\\endif\nCOMMIT;\n")

    for table, columns, rows in datasets:
        _, name = table.split(".")
        with (args.output / f"{name}.csv").open("w", encoding="utf-8", newline="") as output:
            writer = csv.writer(output, lineterminator="\n")
            writer.writerow(columns)
            writer.writerows(rows)

    with (args.output / "documents.json").open("w", encoding="utf-8", newline="\n") as output:
        json.dump(documents, output, ensure_ascii=False, indent=2)
        output.write("\n")


if __name__ == "__main__":
    main()
