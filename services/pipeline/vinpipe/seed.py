import os
import sys

import psycopg

from vinpipe.datagen import generate, render

TABLES = [
    ("crm.accounts", "accounts", ["id", "display_name", "region", "segment", "status", "credit_vnd", "updated_at"]),
    ("erp.orders", "orders", ["id", "account_id", "amount_vnd", "status", "updated_at"]),
    ("erp.credit_requests", "credit_requests",
     ["id", "account_id", "requested_vnd", "reason", "status", "idempotency_key", "updated_at"]),
]


def main():
    seed = int(os.environ.get("DATA_SEED", "28"))
    dsn = (f"host={os.environ.get('PG_HOST', 'postgres')} dbname=capstone user=postgres "
           f"password={os.environ['PG_ADMIN_PASSWORD']}")
    data = generate(seed)
    _, checksum = render(data)
    with psycopg.connect(dsn) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT seed, checksum FROM public.seed_info ORDER BY loaded_at DESC LIMIT 1")
            row = cur.fetchone()
            if row:
                print(f"seed: đã nạp trước đó (seed={row[0]} sha256={row[1]}), bỏ qua")
                return 0
            for table, key, cols in TABLES:
                with cur.copy(f"COPY {table} ({', '.join(cols)}) FROM STDIN") as copy:
                    for r in data[key]:
                        copy.write_row([r[c] for c in cols])
            cur.execute(
                "INSERT INTO public.seed_info(seed, checksum, accounts, orders, credit_requests) VALUES (%s,%s,%s,%s,%s)",
                (seed, checksum, len(data["accounts"]), len(data["orders"]), len(data["credit_requests"])),
            )
        conn.commit()
    print(f"seed: nạp seed={seed} sha256={checksum} accounts={len(data['accounts'])} "
          f"orders={len(data['orders'])} credit_requests={len(data['credit_requests'])}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
