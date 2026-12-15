"""Generate the provisioned dashboard deterministically; no runtime dependencies."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DS = {'type': 'prometheus', 'uid': 'day28-prometheus'}


def build():
    panels = []

    def panel(title, queries, unit='short', stat=False, description=''):
        index = len(panels)
        targets = [{'refId': chr(65 + n), 'expr': expr, 'legendFormat': legend,
                    'range': not stat, 'instant': stat}
                   for n, (expr, legend) in enumerate(queries)]
        item = {
            'id': index + 1, 'title': title, 'type': 'stat' if stat else 'timeseries',
            'description': description, 'datasource': DS,
            'gridPos': {'x': (index % 2) * 12, 'y': (index // 2) * 8, 'w': 12, 'h': 8},
            'targets': targets,
            'fieldConfig': {'defaults': {'unit': unit, 'color': {'mode': 'palette-classic'},
                                        'thresholds': {'mode': 'absolute', 'steps': [{'color': 'green', 'value': None}]}},
                            'overrides': []},
            'options': ({'reduceOptions': {'calcs': ['lastNotNull'], 'fields': '', 'values': False},
                         'colorMode': 'value', 'graphMode': 'none', 'textMode': 'auto'}
                        if stat else {'legend': {'displayMode': 'list', 'placement': 'bottom'},
                                      'tooltip': {'mode': 'multi'}}),
        }
        panels.append(item)

    panel('Targets UP (expected 10)', [('sum(up)', 'UP')], stat=True)
    panel('Target health by service', [('up', '{{job}}')], description='1=UP, 0=DOWN. Missing services remain visibly down during integration.')
    panel('Agent availability - 1h', [('day28:agent_availability:ratio1h', 'availability')], 'percentunit', True,
          'SLO >=99% with >=10 chats/hour. No traffic has no availability value.')
    panel('Chats by outcome', [('sum by (outcome) (rate(day28_agent_chats_total{job="agent-api"}[5m]))', '{{outcome}}')], 'reqps')
    panel('Agent vs LiteLLM p95 - 5m', [
        ('day28:agent_chat_latency:p95_5m', 'agent'),
        ('histogram_quantile(0.95, sum by (le) (rate(litellm_request_total_latency_metric_bucket{job="litellm"}[5m])))', 'LiteLLM')], 's')
    panel('LLM cumulative spend (USD)', [('sum(litellm_spend_metric_total{job="litellm"}) or sum(litellm_spend_metric{job="litellm"})', 'USD')], 'currencyUSD', True,
          'Exporter cumulative spend; may reset on restart. Use Langfuse/provider billing for the full project cost.')
    panel('LLM input tokens / second', [('sum by (model) (rate(litellm_input_tokens_metric_total{job="litellm"}[5m]))', '{{model}}')], 'ops')
    panel('LLM output tokens / second', [('sum by (model) (rate(litellm_output_tokens_metric_total{job="litellm"}[5m]))', '{{model}}')], 'ops')
    panel('Agent tool calls / second', [('sum by (tool) (rate(day28_agent_tool_calls_total{job="agent-api"}[5m]))', '{{tool}}')], 'ops',
          description='Additional integration metric: increment for each actual tool execution; never label with arguments or user IDs.')
    panel('Denied tools by role - 1h', [('sum by (tool, role) (increase(day28_agent_tool_denied_total{job="agent-api"}[1h]))', '{{role}} / {{tool}}')])
    panel('Published Gold version', [('day28_pipeline_gold_version{job="pipeline"}', 'Gold version')], stat=True)
    panel('CDC delay', [('day28_pipeline_cdc_delay_seconds{job="pipeline"}', 'CDC delay')], 's')
    panel('Time since last Gold publication (informational)', [('time() - day28_pipeline_published_seconds{job="pipeline"}', 'publication age')], 's',
          description='May grow normally while sources are unchanged. This is not used for freshness alerts.')
    panel('Bronze successful polls - 5m', [('sum(increase(day28_pipeline_steps_total{job="pipeline",step="bronze",outcome="ok"}[5m]))', 'polls')],
          description='A successful poll must count even when changed=false. This is the pipeline heartbeat.')
    panel('Pipeline steps by result - 10m', [('sum by (step, outcome) (increase(day28_pipeline_steps_total{job="pipeline"}[10m]))', '{{step}} / {{outcome}}')])
    panel('Sandbox outcomes - 1h', [('sum by (outcome) (increase(day28_sandbox_runs_total{job="sandbox-runner"}[1h]))', '{{outcome}}')])
    panel('A2A task outcomes - 1h', [('sum by (outcome) (increase(day28_a2a_tasks_total{job="research-agent"}[1h]))', '{{outcome}}')])
    panel('Firing alerts', [('count(ALERTS{alertstate="firing"}) or vector(0)', 'firing')], stat=True)
    panel('Scrape duration', [('scrape_duration_seconds', '{{job}}')], 's')
    panel('Scraped samples per service', [('scrape_samples_scraped', '{{job}}')])
    return {
        'uid': 'day28-observability', 'title': 'Day 28 - Internal Data Assistant',
        'description': 'CP6 dashboard. Empty panels mean metrics are not yet emitted; no synthetic data or zero fallback for missing application metrics.',
        'tags': ['day28', 'observability', 'cp6'], 'timezone': 'Asia/Ho_Chi_Minh',
        'schemaVersion': 41, 'version': 1, 'refresh': '10s', 'editable': False,
        'time': {'from': 'now-1h', 'to': 'now'}, 'timepicker': {},
        'templating': {'list': []}, 'annotations': {'list': []}, 'links': [], 'panels': panels,
    }


if __name__ == '__main__':
    path = ROOT / 'observability/grafana/dashboards/day28.json'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(build(), ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(f'Wrote {len(build()["panels"])} panels to {path.relative_to(ROOT)}')
