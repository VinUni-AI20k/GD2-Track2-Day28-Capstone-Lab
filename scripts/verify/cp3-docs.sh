#!/usr/bin/env bash
# Running-stack verification: Bash 3.2, jq on host; credentials stay in pipeline.
set +x
set -uo pipefail
COMPOSE="${COMPOSE:-docker compose}"
DOCS_CORPUS_DIR="${DOCS_CORPUS_DIR:-docs-corpus}"
failures=0
compose() { $COMPOSE "$@"; }
pass() { printf 'PASS %s\n' "$1"; }
fail() { printf 'FAIL %s\n' "$1"; failures=$((failures + 1)); }
check() { local label=$1; shift; if "$@"; then pass "$label"; else fail "$label"; fi; }
found=0
for file in "$DOCS_CORPUS_DIR"/*.json; do
    [ -f "$file" ] && found=1
done
if [ "$found" -eq 0 ]; then
    fail "No documents in $DOCS_CORPUS_DIR; deliver the corpus and mount it before running CP3b"
    exit 1
fi
for tool in docker jq; do
    if ! command -v "$tool" >/dev/null 2>&1; then fail "required tool: $tool"; exit 1; fi
done
scratch=$(mktemp -d "${TMPDIR:-/tmp}/day28-cp3-docs.XXXXXX") || exit 1
# Reserve only new files, with noclobber, so even a collision never changes existing data.
temp_id="DOC-VERIFY-9$(date +%s)$$"
temp_file="$DOCS_CORPUS_DIR/$temp_id.json"
bad_file="$DOCS_CORPUS_DIR/DOC-BROKEN-9$(date +%s)$$.json"
own_temp=0
own_bad=0
scheduler=0
run_number=0
if compose ps --status running --services 2>/dev/null | awk '$0=="airflow-scheduler" {found=1} END {exit !found}'; then
    scheduler=1
    printf 'Driver: trigger and poll documents_qdrant via Airflow CLI\n'
else
    printf 'Driver: direct pipeline HTTP calls in DAG order\n'
fi

api() {
    compose exec -T pipeline python - "$@" <<'PY'
import json, os, sys
import httpx
method, path = sys.argv[1:3]
body = json.loads(sys.argv[3]) if len(sys.argv)>3 else None
try:
    response = httpx.request(method, 'http://127.0.0.1:28116'+path, json=body,
        headers={'Authorization':'Bearer '+os.environ['PIPELINE_TOKEN']}, timeout=httpx.Timeout(650, connect=5))
    print(json.dumps({'status':response.status_code, 'body':response.json()}))
except (httpx.HTTPError, ValueError):
    print(json.dumps({'status':0, 'body':{'message':'Pipeline request failed'}}))
    sys.exit(1)
PY
}

# Assertions run next to the application and its lake, never print HTTP headers/keys.
probe() {
    compose exec -T pipeline python - "$@" <<'PY'
import json, sys, uuid
from app.pipeline import Pipeline
from app.documents import chunks, NAMESPACE
p=Pipeline()
d=p.documents
command=sys.argv[1]
def points():
    result=[]
    offset=None
    while True:
        body={'limit':256,'with_payload':True,'with_vector':True}
        if offset is not None:
            body['offset']=offset
        page=d.request('Qdrant','POST','/collections/docs/points/scroll',body)['result']
        result.extend(page['points'])
        offset=page.get('next_page_offset')
        if offset is None:
            return sorted(result,key=lambda r:str(r['id']))
def search(query, roles, doc_id=None):
    data=d.request('LiteLLM','POST','/v1/embeddings',{'model':'embed','input':[query]})['data']
    assert len(data)==1 and len(data[0]['embedding'])==384
    conditions=[{'key':'min_role','match':{'any':roles}}]
    if doc_id:
        conditions.append({'key':'doc_id','match':{'value':doc_id}})
    return d.request('Qdrant','POST','/collections/docs/points/search',
        {'vector':data[0]['embedding'],'filter':{'must':conditions},'limit':10,'with_payload':True})['result']
if command=='snapshot':
    print(json.dumps(points(),sort_keys=True,ensure_ascii=False))
elif command=='inspect':
    info=d.collection()['result']
    assert info['config']['params']['vectors']=={'size':384,'distance':'Cosine'}
    for key in ('doc_id','category','min_role'):
        assert info['payload_schema'][key]['data_type']=='keyword'
    expected={}
    documents=d.rows('silver/documents')
    for doc in documents:
        for index,text in enumerate(chunks(doc['content'])):
            cid=doc['id']+'#'+str(index)
            expected[str(uuid.uuid5(NAMESPACE,cid))]={
                **{k:doc[k] for k in ('title','category','min_role')},'doc_id':doc['id'],
                'chunk_index':index,'chunk_id':cid,'text':text}
    actual=points()
    assert {str(v['id']):v['payload'] for v in actual}==expected
    assert all(len(v['vector'])==384 for v in actual)
    manifest=d.lake.get('manifests/documents.json')
    assert manifest['points']==len(actual)==d.count()
    assert manifest['documents']==len(documents)
elif command=='roles':
    query='Ai được phê duyệt hạn mức tín dụng?'
    analyst=search(query,['viewer','analyst'])
    assert analyst and analyst[0]['payload']['category']=='credit'
    viewer=search(query,['viewer'])
    assert viewer and all(r['payload']['min_role']=='viewer' for r in viewer)
elif command=='temporary':
    found=search('Quy trình kiểm thử tạm thời CP3 xác minh tìm kiếm',['viewer'],sys.argv[2])
    assert found and all(r['payload']['doc_id']==sys.argv[2] for r in found)
elif command=='shrink':
    found=[r for r in points() if r['payload']['doc_id']==sys.argv[2]]
    assert len(found)==1 and found[0]['payload']['chunk_index']==0
    assert found[0]['payload']['text']=='Quy trình kiểm thử tạm thời CP3 đã rút gọn.'
elif command=='deleted':
    assert all(r['payload']['doc_id']!=sys.argv[2] for r in points())
elif command=='quarantine':
    rows=d.rows('quarantine/documents')
    assert any(r['source_file']==sys.argv[2] and r['reason']=='invalid_json' for r in rows)
elif command=='rejected':
    report=d.lake.get('contracts/documents.json')
    assert report['ok'] is False
    assert any(c['name']=='documents_min_role' and sys.argv[2] in c['keys'] for c in report['failed'])
    assert d.lake.children('quarantine/documents_contract')
    print(report['airflow_run_id'])
elif command=='versions':
    print(json.dumps({n:d.lake.version(n) for n in ('bronze/documents','silver/documents','quarantine/documents')},sort_keys=True))
elif command=='reset':
    d.request('Qdrant','DELETE','/collections/docs')
elif command=='lineage':
    events=d.lake.lineage(1000)
    for step in ('docs_bronze','docs_silver','docs_contract','docs_embed'):
        completed=[e for e in events if e['job']['name']==step and e['eventType']=='COMPLETE']
        assert completed and any(e['eventType']=='START' and e['run']['runId']==completed[0]['run']['runId'] for e in events)
    manifest=d.lake.get('manifests/documents.json')
    assert any(e['job']['name']=='docs_embed' and e['eventType']=='COMPLETE' and
        any(o['namespace']==d.qdrant_url and o['name']=='docs' and
            o['outputFacets']['outputStatistics']['rowCount']==manifest['points'] for o in e['outputs']) for e in events)
else:
    raise AssertionError('unknown verification command')
PY
}

direct_run() {
    local step code
    for step in docs_bronze docs_silver docs_contract docs_embed; do
        api POST "/steps/$step" '{"airflow_run_id":"cp3-docs-verify"}' >"$scratch/step" || return 1
        code=$(jq -r .status "$scratch/step")
        if [ "$code" != 200 ]; then
            [ "$code" = 422 ] && return 22
            [ "$code" = 409 ] && return 9
            return 1
        fi
        if [ "$step" = docs_bronze ] && jq -e '.body.changed==false' "$scratch/step" >/dev/null; then return 0; fi
    done
}
drive() {
    local began state status
    run_number=$((run_number+1))
    active_run="cp3-docs-$(date +%s)-$$-$run_number"
    began=$(date +%s)
    if [ "$scheduler" -eq 1 ]; then
        # A scheduler that has just started may not have registered the DAG yet.
        until compose exec -T airflow-scheduler airflow dags trigger --run-id "$active_run" documents_qdrant >/dev/null 2>&1; do
            [ $(( $(date +%s) - began )) -lt 90 ] || return 1
            sleep 5
        done
        while [ $(( $(date +%s) - began )) -lt 900 ]; do
            compose exec -T airflow-scheduler airflow dags list-runs -d documents_qdrant --output json 2>/dev/null |
                grep '^\[{' >"$scratch/runs"  # Airflow also logs to stdout
            state=$(jq -r --arg id "$active_run" '.[] | select(.run_id==$id) | .state' "$scratch/runs")
            case "$state" in success) return 0 ;; failed) return 22 ;; esac
            sleep 2
        done
        return 1
    fi
    while [ $(( $(date +%s) - began )) -lt 900 ]; do
        direct_run; status=$?
        [ "$status" = 9 ] || return "$status"
        sleep 2
    done
    return 1
}
expect_rejected() {
    local status
    drive; status=$?
    case "$status" in 0|22) ;; *) return 1 ;; esac
    probe rejected "$temp_id" >"$scratch/rejected-run" || return 1
    # Confirm the API body/status even when the scheduled DAG was the driver.
    api POST /steps/docs_contract '{"airflow_run_id":"cp3-docs-confirm-422"}' >"$scratch/rejected" || return 1
    jq -e '.status==422 and any(.body.failed[]; .name=="documents_min_role")' "$scratch/rejected" >/dev/null || return 1
    if [ "$scheduler" -eq 1 ]; then
        compose exec -T airflow-scheduler python - "$(cat "$scratch/rejected-run")" <<'PY' >/dev/null || return 1
import sys
from airflow.utils.session import create_session
from sqlalchemy import text
with create_session() as session:
    task=session.execute(text("SELECT state, try_number FROM task_instance WHERE dag_id='documents_qdrant' AND run_id=:run_id AND task_id='docs_contract'"), {'run_id':sys.argv[1]}).one()
    assert task.state=='failed' and task.try_number==1
PY
    fi
}
idle() {
    local began
    began=$(date +%s)
    while [ $(( $(date +%s) - began )) -lt 30 ]; do
        api POST /steps/docs_bronze '{"airflow_run_id":"cp3-docs-idle"}' >"$scratch/idle" || return 1
        if jq -e '.status==409' "$scratch/idle" >/dev/null; then sleep 1; continue; fi
        jq -e '.status==200 and .body.changed==false' "$scratch/idle" >/dev/null
        return $?
    done
    return 1
}
cleanup() {
    local status=$?
    trap - EXIT
    [ "$own_temp" -eq 0 ] || rm -f "$temp_file"
    [ "$own_bad" -eq 0 ] || rm -f "$bad_file"
    if [ "$own_temp" -eq 1 ] || [ "$own_bad" -eq 1 ]; then
        if ! drive >/dev/null 2>&1; then fail 'cleanup: source files removed, index cleanup failed'; status=1; fi
    fi
    rm -rf "$scratch"
    exit "$status"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
trap 'exit 129' HUP

check 'initial corpus load' drive
[ "$failures" -eq 0 ] || exit 1
check 'points equal chunks, exact H3 payloads, 384/Cosine, keyword indexes' probe inspect
check 'Vietnamese credit query and Qdrant role filters' probe roles
[ "$failures" -eq 0 ] || exit 1
# noclobber protects preexisting files; all further edits target these owned files.
if (set -C; : >"$temp_file") 2>/dev/null; then own_temp=1; else fail 'temporary id collision'; exit 1; fi
jq -n --arg id "$temp_id" '{id:$id,title:"Quy trình kiểm thử tạm thời CP3 xác minh tìm kiếm",category:"ops",min_role:"viewer",
 content:([range(0;8)|"Quy trình kiểm thử tạm thời CP3 xác minh tìm kiếm. Đây là tài liệu tạm do bộ xác minh tạo để thử nhập liệu và loại bỏ các đoạn cũ khi nội dung được rút ngắn."]|join("\n\n"))}' >"$temp_file"
check 'add temporary document' drive
check 'temporary document is searchable' probe temporary "$temp_id"
jq '.content="Quy trình kiểm thử tạm thời CP3 đã rút gọn."' "$temp_file" >"$scratch/edit"
cat "$scratch/edit" >"$temp_file"
check 'shorter edit loads' drive
check 'shorter edit leaves no stale chunks' probe shrink "$temp_id"
probe snapshot >"$scratch/before-bad" || exit 1
jq '.min_role="invalid"' "$temp_file" >"$scratch/edit"
cat "$scratch/edit" >"$temp_file"
check 'invalid min_role: 422, scheduled task fails without retry' expect_rejected
probe snapshot >"$scratch/after-bad" || exit 1
check 'contract failure leaves Qdrant unchanged' cmp -s "$scratch/before-bad" "$scratch/after-bad"
jq '.min_role="viewer"' "$temp_file" >"$scratch/edit"
cat "$scratch/edit" >"$temp_file"
check 'fix contract and load' drive
rm -f "$temp_file"
check 'delete source document' drive
check 'all deleted document points gone' probe deleted "$temp_id"
probe snapshot >"$scratch/before-broken" || exit 1
if (set -C; printf '{broken' >"$bad_file") 2>/dev/null; then own_bad=1; else fail 'broken file id collision'; exit 1; fi
check 'broken JSON does not block the corpus' drive
check 'broken JSON is quarantined' probe quarantine "${bad_file##*/}"
probe snapshot >"$scratch/after-broken" || exit 1
check 'broken JSON leaves other points unchanged' cmp -s "$scratch/before-broken" "$scratch/after-broken"
probe versions >"$scratch/versions-before" || exit 1
check 'rerun returns changed=false' idle
probe versions >"$scratch/versions-after" || exit 1
check 'idle rerun preserves Delta versions' cmp -s "$scratch/versions-before" "$scratch/versions-after"
probe reset || { fail 'delete Qdrant docs collection for reset scenario'; exit 1; }
check 'reset collection rebuilt by next run' drive
check 'rebuilt collection matches complete corpus' probe inspect
check 'documents lineage and Qdrant output rowCount present' probe lineage
[ "$failures" -eq 0 ]
