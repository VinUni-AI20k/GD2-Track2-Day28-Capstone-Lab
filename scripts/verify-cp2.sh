#!/usr/bin/env bash
source "$(dirname "$0")/lib.sh"
start_evidence cp2-cdc.txt
KT=/opt/kafka/bin

section "Bộ sinh dữ liệu xác định (seed=${DATA_SEED})"
a=$(docker compose run --rm --no-deps seed python -m vinpipe.datagen --seed "$DATA_SEED")
b=$(docker compose run --rm --no-deps seed python -m vinpipe.datagen --seed "$DATA_SEED")
c=$(docker compose run --rm --no-deps seed python -m vinpipe.datagen --seed "$((DATA_SEED + 1))")
echo "lần 1: $a"; echo "lần 2: $b"; echo "seed khác: $c"
check "hai lần chạy cùng seed -> cùng checksum" test "$a" = "$b"
check "seed khác -> checksum khác" test "${a#*sha256=}" != "${c#*sha256=}"
psql_c -c "SELECT 'seed_info', seed, checksum, accounts, orders, credit_requests FROM public.seed_info"
check "checksum đã nạp khớp bộ sinh" test "$(psql_c -c 'SELECT checksum FROM public.seed_info LIMIT 1')" = "${a#*sha256=}"

section "Số dòng nguồn"
psql_c -c "SELECT 'crm.accounts', count(*) FROM crm.accounts UNION ALL SELECT 'erp.orders', count(*) FROM erp.orders UNION ALL SELECT 'erp.credit_requests', count(*) FROM erp.credit_requests"
psql_c -c "SELECT segment, count(*), max(credit_vnd) FROM crm.accounts GROUP BY 1 ORDER BY 1"
psql_c -c "SELECT count(DISTINCT region) AS regions FROM crm.accounts"
check ">= 200 khách, 2000 đơn, 300 yêu cầu" test "$(psql_c -c "SELECT (SELECT count(*) FROM crm.accounts) >= 200 AND (SELECT count(*) FROM erp.orders) >= 2000 AND (SELECT count(*) FROM erp.credit_requests) >= 300")" = "t"

section "Debezium connector"
status=$(curl -s "$CONNECT/connectors/vin-postgres-cdc/status")
echo "$status" | jq -c '{name, connector: .connector.state, tasks: [.tasks[].state]}'
check "connector RUNNING" jq_ok '.connector.state == "RUNNING" and (.tasks | all(.state == "RUNNING"))' "$status"
curl -s "$CONNECT/connectors/vin-postgres-cdc/config" | jq -c '{"database.password", "publication.name", "slot.name", "table.include.list", "snapshot.mode"}'
psql_c -c "SELECT slot_name, plugin, active FROM pg_replication_slots"

section "Topic Kafka"
docker compose exec -T kafka $KT/kafka-topics.sh --bootstrap-server localhost:9092 --list | grep '^vin\.'
check "đủ 3 topic vin.*" test "$(docker compose exec -T kafka $KT/kafka-topics.sh --bootstrap-server localhost:9092 --list | grep -cE '^vin\.(crm\.accounts|erp\.orders|erp\.credit_requests)$')" = "3"
for t in crm.accounts erp.orders erp.credit_requests; do
  end=$(docker compose exec -T kafka $KT/kafka-get-offsets.sh --bootstrap-server localhost:9092 --topic "vin.$t" | awk -F: '{s+=$3} END {print s}')
  rows=$(psql_c -c "SELECT count(*) FROM $t")
  echo "vin.$t: offset cuối=$end, dòng nguồn=$rows"
  check "snapshot vin.$t đủ dòng" test "$end" -ge "$rows"
done

section "Sửa credit_vnd một khách -> thấy sự kiện trong topic"
acc=$(psql_c -c "SELECT id FROM crm.accounts WHERE credit_vnd >= 2000000 ORDER BY id LIMIT 1")
old=$(psql_c -c "SELECT credit_vnd FROM crm.accounts WHERE id='$acc'")
new=$((old - 1000000))
end=$(docker compose exec -T kafka $KT/kafka-get-offsets.sh --bootstrap-server localhost:9092 --topic vin.crm.accounts | awk -F: '{print $3}')
t0=$(date +%s.%N)
psql_c -c "UPDATE crm.accounts SET credit_vnd = $new WHERE id = '$acc'" >/dev/null
msg=$(docker compose exec -T kafka $KT/kafka-console-consumer.sh --bootstrap-server localhost:9092 --topic vin.crm.accounts \
  --partition 0 --offset "$end" --max-messages 1 --timeout-ms 30000 2>/dev/null)
t1=$(date +%s.%N)
echo "$acc: $old -> $new; sự kiện nhận sau $(awk "BEGIN {printf \"%.2f\", $t1 - $t0}")s"
echo "$msg" | jq -c '{op, before, after: {id: .after.id, credit_vnd: .after.credit_vnd, updated_at: .after.updated_at}, source: {lsn: .source.lsn, ts_ms: .source.ts_ms}}'
check "sự kiện op=u mang credit_vnd mới" jq_ok ".op == \"u\" and .after.id == \"$acc\" and .after.credit_vnd == $new" "$msg"
psql_c -c "UPDATE crm.accounts SET credit_vnd = $old WHERE id = '$acc'" >/dev/null
echo "đã trả $acc về $old (tạo thêm một sự kiện u)"

finish
