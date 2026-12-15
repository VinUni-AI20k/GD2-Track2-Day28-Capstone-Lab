#!/usr/bin/env python3
"""Deterministic data generator for Day 28 Capstone (crm.accounts, erp.orders, erp.credit_requests)."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
from datetime import datetime, timedelta, timezone
from pathlib import Path

REGIONS = [
    "Đông Bắc Bộ",
    "Tây Bắc Bộ",
    "Đồng bằng sông Hồng",
    "Bắc Trung Bộ",
    "Duyên hải Nam Trung Bộ",
    "Tây Nguyên",
    "Đông Nam Bộ",
    "Đồng bằng sông Cửu Long",
]

COMPANY_PREFIXES = [
    "Công ty TNHH",
    "Công ty Cổ phần",
    "Tập đoàn",
    "Doanh nghiệp Tư nhân",
]

COMPANY_CORES = [
    "Minh Phát",
    "Hoàng Gia",
    "Đại Nam",
    "Phương Đông",
    "Tân Tiến",
    "Việt Hưng",
    "An Phú",
    "Thịnh Vượng",
    "Bình Minh",
    "Thành Công",
    "Hòa Bình",
    "Nam Việt",
    "Trường Sơn",
    "Sài Gòn Xanh",
    "Hà Nội Mới",
    "Mê Kông",
    "Cửu Long",
    "Thăng Long",
    "Phú Quý",
    "Kim Long",
]

COMPANY_SECTORS = [
    "Thương mại",
    "Xây dựng",
    "Logistics",
    "Công nghệ",
    "Nông sản",
    "Thực phẩm",
    "Dược phẩm",
    "Cơ khí",
    "Vật liệu",
    "Năng lượng",
]

SEGMENT_CAPS_VND = {
    "sme": 400_000_000,
    "mid": 2_000_000_000,
    "enterprise": 10_000_000_000,
}

CREDIT_REASONS = [
    "Mở rộng quy mô đơn hàng quý tới",
    "Bổ sung vốn lưu động cho hợp đồng mới",
    "Tăng hạn mức nhập hàng mùa cao điểm",
    "Đáp ứng nhu cầu thanh toán chuỗi cung ứng",
    "Ký kết hợp đồng phân phối khu vực",
]

# Fixed, so output stays deterministic. Rows span 180 days up to mid-December 2026, which leaves
# customers with orders paid in the last 90 days, as policy DOC-CREDIT-01 requires.
BASE_TIME = datetime(2026, 6, 15, 0, 0, 0, tzinfo=timezone.utc)


def _iso_ts(rng: random.Random, max_days: int = 180) -> str:
    delta = timedelta(
        days=rng.randint(0, max_days),
        hours=rng.randint(0, 23),
        minutes=rng.randint(0, 59),
        seconds=rng.randint(0, 59),
    )
    return (BASE_TIME + delta).isoformat()


def generate_dataset(
    seed: int,
    num_accounts: int = 200,
    num_orders: int = 2000,
    num_credit_requests: int = 300,
) -> dict[str, list[dict]]:
    rng = random.Random(seed)

    accounts: list[dict] = []
    for i in range(1, num_accounts + 1):
        acc_id = f"C-{1000 + i}"
        segment = rng.choices(["sme", "mid", "enterprise"], weights=[0.55, 0.30, 0.15])[0]
        cap_millions = SEGMENT_CAPS_VND[segment] // 1_000_000
        min_millions = max(10, cap_millions // 10)
        credit_vnd = rng.randint(min_millions, cap_millions) * 1_000_000

        name = (
            f"{rng.choice(COMPANY_PREFIXES)} "
            f"{rng.choice(COMPANY_SECTORS)} "
            f"{rng.choice(COMPANY_CORES)} {i}"
        )
        accounts.append(
            {
                "id": acc_id,
                "display_name": name,
                "region": rng.choice(REGIONS),
                "segment": segment,
                "status": rng.choices(["active", "paused", "pending"], weights=[0.8, 0.1, 0.1])[0],
                "credit_vnd": credit_vnd,
                "updated_at": _iso_ts(rng),
            }
        )

    account_ids = [a["id"] for a in accounts]

    orders: list[dict] = []
    for i in range(1, num_orders + 1):
        orders.append(
            {
                "id": f"O-{10000 + i}",
                "account_id": rng.choice(account_ids),
                "amount_vnd": rng.randint(5, 500) * 1_000_000,
                "status": rng.choices(["draft", "confirmed", "paid"], weights=[0.2, 0.45, 0.35])[0],
                "updated_at": _iso_ts(rng),
            }
        )

    credit_requests: list[dict] = []
    for i in range(1, num_credit_requests + 1):
        acc = rng.choice(accounts)
        cap_millions = SEGMENT_CAPS_VND[acc["segment"]] // 1_000_000
        req_vnd = rng.randint(10, cap_millions) * 1_000_000
        reason = rng.choice(CREDIT_REASONS)
        idem_raw = f"{seed}:{acc['id']}:{i}:{req_vnd}"
        idem_key = hashlib.sha256(idem_raw.encode("utf-8")).hexdigest()[:32]

        credit_requests.append(
            {
                "id": f"R-{1000 + i}",
                "account_id": acc["id"],
                "requested_vnd": req_vnd,
                "reason": reason,
                "status": rng.choices(["submitted", "approved", "rejected"], weights=[0.4, 0.45, 0.15])[0],
                "idempotency_key": idem_key,
                "updated_at": _iso_ts(rng),
            }
        )

    return {
        "accounts": accounts,
        "orders": orders,
        "credit_requests": credit_requests,
    }


def write_jsonl(dataset: dict[str, list[dict]], out_dir: Path) -> dict[str, str]:
    out_dir.mkdir(parents=True, exist_ok=True)
    checksums: dict[str, str] = {}
    for name, rows in dataset.items():
        path = out_dir / f"{name}.jsonl"
        content = "\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n"
        data = content.encode("utf-8")
        path.write_bytes(data)
        checksums[name] = hashlib.sha256(data).hexdigest()
    return checksums


def load_postgres(dataset: dict[str, list[dict]], dsn: str) -> None:
    try:
        import psycopg
    except ImportError as exc:
        raise RuntimeError("psycopg is required for --load-pg (pip install psycopg[binary])") from exc

    with psycopg.connect(dsn) as conn:
        with conn.cursor() as cur:
            cur.executemany(
                """
                INSERT INTO crm.accounts (id, display_name, region, segment, status, credit_vnd, updated_at)
                VALUES (%(id)s, %(display_name)s, %(region)s, %(segment)s, %(status)s, %(credit_vnd)s, %(updated_at)s)
                ON CONFLICT (id) DO NOTHING
                """,
                dataset["accounts"],
            )
            cur.executemany(
                """
                INSERT INTO erp.orders (id, account_id, amount_vnd, status, updated_at)
                VALUES (%(id)s, %(account_id)s, %(amount_vnd)s, %(status)s, %(updated_at)s)
                ON CONFLICT (id) DO NOTHING
                """,
                dataset["orders"],
            )
            cur.executemany(
                """
                INSERT INTO erp.credit_requests (id, account_id, requested_vnd, reason, status, idempotency_key, updated_at)
                VALUES (%(id)s, %(account_id)s, %(requested_vnd)s, %(reason)s, %(status)s, %(idempotency_key)s, %(updated_at)s)
                ON CONFLICT (id) DO NOTHING
                """,
                dataset["credit_requests"],
            )
        conn.commit()


def main() -> None:
    parser = argparse.ArgumentParser(description="Deterministic Day 28 data generator")
    parser.add_argument("--seed", type=int, default=42, help="Random seed (default: 42)")
    parser.add_argument("--accounts", type=int, default=200, help="Number of accounts (>=200)")
    parser.add_argument("--orders", type=int, default=2000, help="Number of orders (>=2000)")
    parser.add_argument("--credit-requests", type=int, default=300, help="Number of credit requests (>=300)")
    parser.add_argument("--out-dir", type=Path, default=Path("data-gen/out"), help="Output directory")
    parser.add_argument("--load-pg", action="store_true", help="Load generated data into Postgres")
    parser.add_argument("--pg-dsn", type=str, default=os.environ.get("PG_DSN", ""), help="Postgres DSN")
    args = parser.parse_args()

    dataset = generate_dataset(
        seed=args.seed,
        num_accounts=args.accounts,
        num_orders=args.orders,
        num_credit_requests=args.credit_requests,
    )
    checksums = write_jsonl(dataset, args.out_dir)

    print(f"Generated with seed={args.seed} -> {args.out_dir}")
    for name, digest in checksums.items():
        print(f"  {name}.jsonl: {len(dataset[name])} rows | sha256={digest}")

    if args.load_pg:
        if not args.pg_dsn:
            raise SystemExit("--pg-dsn or PG_DSN env var is required with --load-pg")
        load_postgres(dataset, args.pg_dsn)
        print("Loaded into Postgres successfully.")


if __name__ == "__main__":
    main()
