"""Static H1/H2 catalogue; no database access or credentials."""


def columns(**definitions):
    return {name: {"type": spec.split(": ", 1)[0], "meaning": spec.split(": ", 1)[1]}
            for name, spec in definitions.items()}


ROLES = ["viewer", "analyst", "admin"]
DOMAINS = {"segment": ["sme", "mid", "enterprise"], "status": ["active", "paused", "pending"]}
CAPS = {"sme": 400_000_000, "mid": 2_000_000_000, "enterprise": 10_000_000_000}
REVENUE = "confirmed_orders counts orders with status IN ('confirmed','paid'); confirmed_total_vnd sums their amount_vnd, or 0."
ACCOUNT = columns(
    display_name="text: Fictional customer display name", region="text: Customer region",
    segment="text: Customer segment", status="text: Customer lifecycle status",
    credit_vnd="bigint: Current credit limit in integer VND (nonnegative)")
COUNTS = columns(
    confirmed_orders="bigint: Number of confirmed or paid orders",
    confirmed_total_vnd="bigint: Sum of confirmed and paid order amounts in integer VND",
    open_credit_requests="bigint: Number of credit requests with status submitted")
UPDATED = columns(updated_at="timestamptz: Source last update time, ISO 8601 with timezone")

CATALOGUE = {
    "crm.accounts": {
        "tool": "read_crm", "roles": ROLES,
        "columns": {**columns(id="text: Primary key C-<digits>"), **ACCOUNT, **UPDATED},
        "domains": DOMAINS, "credit_caps_vnd": CAPS,
    },
    "erp.orders": {
        "tool": "read_erp(kind='orders')", "roles": ["analyst", "admin"],
        "columns": {**columns(id="text: Primary key O-<digits>", account_id="text: FK to crm.accounts.id",
                              amount_vnd="bigint: Order amount in integer VND (nonnegative)",
                              status="text: Order lifecycle status"), **UPDATED},
        "domains": {"status": ["draft", "confirmed", "paid"]}, "revenue_definition": REVENUE,
    },
    "erp.credit_requests": {
        "tool": "read_erp(kind='credit_requests')", "roles": ["analyst", "admin"],
        "columns": {**columns(id="text: Primary key R-<digits>", account_id="text: FK to crm.accounts.id",
                              requested_vnd="bigint: Requested increase in integer VND (positive)",
                              reason="text: Request justification", status="text: Request lifecycle status",
                              idempotency_key="text: Unique write deduplication key; never returned by read_erp"), **UPDATED},
        "domains": {"status": ["submitted", "approved", "rejected"]},
    },
    "gold.account_facts": {
        "tool": "query_gold(view='account_facts')", "roles": ROLES,
        "columns": {**columns(account_id="text: One row per customer, source crm.accounts.id"), **ACCOUNT, **COUNTS},
        "domains": DOMAINS, "credit_caps_vnd": CAPS, "revenue_definition": REVENUE,
        "notes": "Published snapshot; accounts without orders/requests remain with zero counts and sums. All fields non-null.",
    },
    "gold.region_summary": {
        "tool": "query_gold(view='region_summary')", "roles": ROLES,
        "columns": {**columns(region="text: Grouping region from account_facts",
                              accounts="bigint: Count of all customers in region",
                              active_accounts="bigint: Count with account status active",
                              credit_total_vnd="bigint: Sum of customer credit_vnd in integer VND"), **COUNTS},
        "domains": {}, "revenue_definition": REVENUE,
        "notes": "Counts and revenue summed from account_facts by region; all fields non-null. Both Gold views share published_at and gold_version (account_facts Delta version).",
    },
}
