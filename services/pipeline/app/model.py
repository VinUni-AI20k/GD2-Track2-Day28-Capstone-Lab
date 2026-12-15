import pyarrow as pa

S = pa.string()
I = pa.int64()
T = pa.timestamp("us", tz="UTC")
BRONZE = [("topic", S), ("offset_id", I), ("key_id", S), ("op", S),
          ("after_json", S), ("source_ms", I)]
QUARANTINE = [("topic", S), ("offset_id", I), ("key", S), ("raw_value", S),
              ("reason", S), ("quarantined_at", S), ("airflow_run_id", S)]
SILVER = {
    "accounts": [("id", S), ("display_name", S), ("region", S), ("segment", S),
                 ("status", S), ("credit_vnd", I), ("updated_at", T)],
    "orders": [("id", S), ("account_id", S), ("amount_vnd", I), ("status", S), ("updated_at", T)],
    "credit_requests": [("id", S), ("account_id", S), ("requested_vnd", I), ("reason", S),
                        ("status", S), ("idempotency_key", S), ("updated_at", T)],
}
TOPICS = dict(zip(("vin.crm.accounts", "vin.erp.orders", "vin.erp.credit_requests"), SILVER))
PREFIX = dict(zip(TOPICS, ("C", "O", "R")))
FACTS = [("account_id", S), *SILVER["accounts"][1:-1], ("confirmed_orders", I),
         ("confirmed_total_vnd", I), ("open_credit_requests", I)]
REGIONS = [("region", S), ("accounts", I), ("active_accounts", I), ("credit_total_vnd", I),
           ("confirmed_orders", I), ("confirmed_total_vnd", I), ("open_credit_requests", I)]
TABLES = ["bronze/cdc", "quarantine/cdc_events", *("silver/" + n for n in SILVER),
          "gold/account_facts", "gold/region_summary"]
JOBS = {"bronze": "cdc_to_bronze", "silver": "bronze_to_silver", "contract": "contract_check",
        "gold": "silver_to_gold", "publish": "publish"}
