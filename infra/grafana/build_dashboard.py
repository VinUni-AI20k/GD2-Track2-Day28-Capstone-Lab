#!/usr/bin/env python3
"""Sinh infra/grafana/dashboards/day28.json (>= 12 panel). Chay: python3 infra/grafana/build_dashboard.py"""
import json
import pathlib

DS = {"type": "prometheus", "uid": "prom"}
panels = []
_id = 0


def panel(title, kind, exprs, x, y, w=8, h=7, unit=None, legends=None, **extra):
    global _id
    _id += 1
    targets = []
    for i, e in enumerate(exprs):
        t = {"refId": chr(65 + i), "datasource": DS, "expr": e}
        if legends and i < len(legends):
            t["legendFormat"] = legends[i]
        targets.append(t)
    p = {
        "id": _id, "title": title, "type": kind, "datasource": DS, "targets": targets,
        "gridPos": {"x": x, "y": y, "w": w, "h": h},
        "fieldConfig": {"defaults": {"unit": unit or "short"}, "overrides": []},
        "options": {},
    }
    p.update(extra)
    panels.append(p)


# Hang 1: suc khoe
panel("Target up / tong", "stat", ['sum(up)', 'count(up)'], 0, 0, 4, 5, legends=["up", "tong"])
panel("Trang thai tung target (1=up)", "state-timeline", ['up'], 4, 0, 12, 5, legends=["{{service}}"],
      fieldConfig={"defaults": {"mappings": [{"type": "value", "options": {"0": {"text": "DOWN", "color": "red"}, "1": {"text": "UP", "color": "green"}}}]}, "overrides": []})
panel("Phien ban Gold da cong bo", "stat", ['max(day28_pipeline_gold_version)'], 16, 0, 4, 5)
panel("Do tuoi Gold (giay tu lan publish cuoi)", "stat", ['time() - max(day28_pipeline_published_seconds)'], 20, 0, 4, 5, unit="s")

# Hang 2: agent
panel("Chat theo ket qua (req/s)", "timeseries", ['sum by (outcome) (rate(day28_agent_chats_total[1m]))'], 0, 5, legends=["{{outcome}}"], unit="reqps")
panel("Do tre p95: agent vs LiteLLM", "timeseries",
      ['histogram_quantile(0.95, sum by (le) (rate(day28_agent_chat_seconds_bucket[5m])))',
       'histogram_quantile(0.95, sum by (le) (rate(litellm_request_total_latency_metric_bucket[5m])))'],
      8, 5, legends=["agent /chat p95", "LiteLLM p95"], unit="s")
panel("Goi tool theo ten (calls/s)", "timeseries", ['sum by (tool) (rate(day28_mcp_tool_calls_total[5m]))'], 16, 5, legends=["{{tool}}"], unit="ops")

# Hang 3: LLM
panel("Chi phi LLM (USD, tong)", "stat", ['sum(litellm_spend_metric_total)'], 0, 12, unit="currencyUSD")
panel("Token vao / ra (token/s)", "timeseries",
      ['sum(rate(litellm_input_tokens_metric_total[5m]))', 'sum(rate(litellm_output_tokens_metric_total[5m]))'],
      8, 12, legends=["vao", "ra"])
panel("Tool bi tu choi theo vai tro", "timeseries",
      ['sum by (tool, role) (increase(day28_agent_tool_denied_total[5m]))',
       'sum by (tool, role) (increase(day28_mcp_tool_denied_total[5m]))'],
      16, 12, legends=["agent {{tool}}/{{role}}", "mcp {{tool}}/{{role}}"])

# Hang 4: du lieu + sandbox
panel("Tre CDC (giay)", "timeseries", ['max(day28_pipeline_cdc_delay_seconds)'], 0, 19, unit="s")
panel("Buoc pipeline theo ket qua", "timeseries", ['sum by (step, outcome) (increase(day28_pipeline_steps_total[5m]))'], 8, 19, legends=["{{step}}/{{outcome}}"])
panel("Sandbox va A2A", "timeseries",
      ['sum by (outcome) (increase(day28_sandbox_runs_total[5m]))', 'sum by (outcome) (increase(day28_a2a_tasks_total[5m]))'],
      16, 19, legends=["sandbox {{outcome}}", "a2a {{outcome}}"])

dash = {
    "uid": "day28", "title": "Day28 - Tro ly du lieu noi bo", "tags": ["day28"], "timezone": "browser",
    "schemaVersion": 41, "version": 1, "refresh": "10s", "time": {"from": "now-30m", "to": "now"},
    "panels": panels,
}
out = pathlib.Path(__file__).parent / "dashboards" / "day28.json"
out.parent.mkdir(parents=True, exist_ok=True)
out.write_text(json.dumps(dash, ensure_ascii=False, indent=2), encoding="utf-8")
print(f"{out}: {len(panels)} panel")
