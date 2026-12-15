#!/usr/bin/env bash
# CP6 (Anh Tu): Prometheus 10/10 target, luat SLO khong bao sai khi nhan roi, Grafana >= 12 panel co du lieu,
# canh bao bat/tat dung khi tat/bat `pipeline`, trace Langfuse theo sessionId.
# Dung qua `make verify S=cp6-observability`. Can DAY DU stack (make up). Script tat/bat lai container `pipeline`.
. "$(dirname "$0")/../lib/common.sh"

PM="http://127.0.0.1:${PORT_PROMETHEUS:-28106}"
GF="http://127.0.0.1:${PORT_GRAFANA:-28105}"; GA="admin:${GRAFANA_ADMIN_PASSWORD}"
LF="http://127.0.0.1:${PORT_LANGFUSE:-28109}"; LK="$LANGFUSE_INIT_PROJECT_PUBLIC_KEY:$LANGFUSE_INIT_PROJECT_SECRET_KEY"
alerts() { curl -s "$PM/api/v1/alerts" | jq -r '[.data.alerts[]|select(.state=="firing")|.labels.alertname+"/"+(.labels.job//"-")]|sort|join(" ")'; }

echo "== Prometheus"
curl -fsS "$PM/-/ready" >/dev/null && pass "Prometheus ready" || fail "Prometheus chua ready"
read -r UP TOTAL < <(curl -s "$PM/api/v1/targets" | jq -r '.data.activeTargets as $a | "\([$a[]|select(.health=="up")]|length) \($a|length)"' 2>/dev/null || echo "0 0")
curl -s "$PM/api/v1/targets" | jq -r '.data.activeTargets[]|select(.health!="up")|"      down: "+.labels.job' 2>/dev/null
[ "$TOTAL" -ge 10 ] && [ "$UP" = "$TOTAL" ] && pass "Prometheus $UP/$TOTAL target up" || fail "Prometheus chi $UP/$TOTAL target up (can 10/10)"
RULES="$(curl -s "$PM/api/v1/rules" | jq -r '[.data.groups[].rules[]|select(.health!="ok")]|length')"
[ "$RULES" = "0" ] && pass "moi luat SLO health=ok" || fail "$RULES luat loi"

echo "== Canh bao khong bao sai khi nhan roi"
# Chat availability/latency chi duoc kich hoat khi co luu luong; luc nhan roi (khong chat) phai im lang.
IDLE="$(alerts)"
echo "$IDLE" | grep -qE "ChatAvailabilityLow|ChatLatencyP95High" && fail "SLO chat bao sai khi nhan roi: $IDLE" || pass "ChatAvailabilityLow/ChatLatencyP95High khong bao khi nhan roi"

echo "== Canh bao bat/tat khi tat/bat pipeline"
PID="$(docker ps -q --filter label=com.docker.compose.service=pipeline | head -1)"
if [ -z "$PID" ]; then
  fail "khong thay container pipeline dang chay (can make up day du)"
else
  [ -z "$(alerts | tr ' ' '\n' | grep -E '^ScrapeDown/pipeline$')" ] && pass "truoc khi tat: khong co ScrapeDown/pipeline" || fail "ScrapeDown/pipeline dang bao truoc khi tat"
  docker stop "$PID" >/dev/null
  on=0; for _ in $(seq 1 30); do sleep 5; alerts | tr ' ' '\n' | grep -q '^ScrapeDown/pipeline$' && on=1 && break; done
  [ $on = 1 ] && pass "tat pipeline -> ScrapeDown/pipeline firing" || fail "tat pipeline nhung khong co canh bao sau 150s"
  docker start "$PID" >/dev/null
  off=0; for _ in $(seq 1 36); do sleep 5; alerts | tr ' ' '\n' | grep -q '^ScrapeDown/pipeline$' || { off=1; break; }; done
  [ $off = 1 ] && pass "bat lai pipeline -> canh bao tat" || fail "bat lai pipeline nhung canh bao van bao sau 180s"
fi

echo "== Grafana"
curl -fsS "$GF/api/health" >/dev/null && pass "Grafana health" || fail "Grafana khong len"
DS="$(curl -s -u "$GA" "$GF/api/datasources" | jq -r '.[0].uid')"
curl -s -u "$GA" "$GF/api/datasources/uid/$DS/health" | jq -e '.status=="OK"' >/dev/null && pass "datasource Prometheus OK" || fail "datasource Prometheus loi"
UID_D="$(curl -s -u "$GA" "$GF/api/search?type=dash-db" | jq -r '.[0].uid')"
PANELS="$(curl -s -u "$GA" "$GF/api/dashboards/uid/$UID_D" | jq '[.dashboard.panels[]|select(.targets)]|length')"
[ "$PANELS" -ge 12 ] && pass "dashboard co $PANELS panel (>= 12)" || fail "dashboard chi co $PANELS panel"
WITH=0
while IFS= read -r expr; do
  expr="${expr//\$__rate_interval/5m}"; expr="${expr//\$__interval/1m}"
  n="$(curl -s --get "$PM/api/v1/query" --data-urlencode "query=$expr" | jq -r '.data.result|length')"
  [ "${n:-0}" -gt 0 ] && WITH=$((WITH+1))
done < <(curl -s -u "$GA" "$GF/api/dashboards/uid/$UID_D" | jq -r '.dashboard.panels[]|select(.targets)|.targets[0].expr // empty')
[ "$WITH" -ge 12 ] && pass "$WITH/$PANELS panel co du lieu (>= 12)" || fail "chi $WITH/$PANELS panel co du lieu (can >= 12; chay them chat/pipeline de sinh so lieu)"

echo "== Langfuse trace theo sessionId = <user>:<thread>"
S="$(curl -s -u "$LK" "$LF/api/public/traces?limit=50" | jq -r '[.data[]|select((.sessionId//"")|test("^[a-z]+:.+"))]|length')"
[ "${S:-0}" -ge 1 ] && pass "co $S trace voi sessionId dang <user>:<thread>" || fail "chua co trace voi sessionId <user>:<thread> (can chay make test / chat qua agent-api)"
T="$(curl -s -u "$LK" "$LF/api/public/observations?limit=100" | jq -r '[.data[]|select(.type=="SPAN" or .type=="TOOL")|.name]|unique|length')"
[ "${T:-0}" -ge 1 ] && pass "trace co span theo tung cong cu ($T ten span khac nhau)" || fail "chua thay span cong cu trong Langfuse"

finish
