"""Independent Gold checks and real MCP/Qdrant document lifecycle verification."""
import hashlib
import json
from pathlib import Path
import time
import uuid

from check_tools import jwt, rpc
from generate import DATA
from lab import check, verify
from runtime import compose, http, sql, values, ENV

env = values(ENV)


def tool_documents(tool, args, role='viewer'):
    result = rpc(28113, jwt(role), 'tools/call', tool, args)
    check(not result.get('isError'), f'{role} {tool} failed')
    documents = {}
    def collect(value):
        if isinstance(value, list):
            for item in value:
                collect(item)
        elif isinstance(value, dict):
            if 'doc_id' in value:
                documents[value['doc_id']] = value
            elif 'result' in value:
                collect(value['result'])
    collect(result.get('structuredContent'))
    for block in result.get('content', []):
        if block.get('type') == 'text':
            try:
                collect(json.loads(block['text']))
            except ValueError:
                pass
    return list(documents.values())


def document_steps():
    run_id = 'handoff-docs-' + uuid.uuid4().hex
    for step in ('docs_bronze','docs_silver','docs_contract','docs_embed'):
        http(28116, '/steps/' + step, env['PIPELINE_TOKEN'], {'airflow_run_id': run_id})


def point(doc_id):
    _, response = http(28107, '/collections/docs/points/scroll', payload={
        'filter': {'must': [{'key':'doc_id','match':{'value':doc_id}}]},
        'limit': 2, 'with_payload': True, 'with_vector': False,
    }, headers={'api-key': env['QDRANT_API_KEY']})
    return response['result']['points']


def gold_truth(log):
    # Correlated subqueries independently check the production aggregation joins.
    code = '''import json
import pipeline as p
with p.as_db(p.tables.values()) as db:
    expected=db.execute("""SELECT a.id account_id,a.display_name,a.region,a.segment,a.credit_vnd,
        (SELECT count(*) FROM orders o WHERE o.account_id=a.id AND o.status IN ('confirmed','paid')) confirmed_orders,
        (SELECT coalesce(sum(o.amount_vnd),0)::BIGINT FROM orders o WHERE o.account_id=a.id AND o.status IN ('confirmed','paid')) confirmed_total_vnd,
        (SELECT count(*) FROM credit_requests r WHERE r.account_id=a.id AND r.status='submitted') open_requests
        FROM accounts a ORDER BY a.id""").fetch_arrow_table().to_pylist()
m=p.get(p.manifest)
actual=sorted(p.rows('gold/account_facts',m['gold_version']),key=lambda r:r['account_id'])
if actual!=expected: raise RuntimeError('Gold differs from independent Silver SQL')
regions={}
for row in expected:
    total=regions.setdefault(row['region'],dict(region=row['region'],accounts=0,confirmed_orders=0,confirmed_total_vnd=0))
    total['accounts']+=1
    total['confirmed_orders']+=row['confirmed_orders']
    total['confirmed_total_vnd']+=row['confirmed_total_vnd']
if sorted(p.rows('gold/region_summary',m['region_version']),key=lambda r:r['region'])!=sorted(regions.values(),key=lambda r:r['region']):
    raise RuntimeError('Region totals differ from independent aggregation')
with p.psycopg.connect(p.env('INGEST_DSN'),row_factory=p.psycopg.rows.dict_row) as con:
    serving=con.execute('SELECT * FROM serving.account_features ORDER BY account_id').fetchall()
if serving!=[dict(row,gold_version=m['gold_version']) for row in expected]:
    raise RuntimeError('Serving differs from published Gold')
print(json.dumps(dict(accounts=len(actual),regions=len(regions),gold_version=m['gold_version'],
    confirmed_total_vnd=sum(r['confirmed_total_vnd'] for r in expected),sample_ids=[r['account_id'] for r in expected[:3]])))
'''
    result = json.loads(compose('exec','-T','pipeline','python','-c',code,capture=True))
    for account_id in result.pop('sample_ids'):
        _, fact = http(28116, '/facts/' + account_id, env['PIPELINE_TOKEN'])
        check(fact['gold_version'] == result['gold_version'], 'Facts API publication version mismatch')
    log('PASS all account facts vs independent Silver SQL, all regions and Postgres serving: ' + json.dumps(result))


def validate(log):
    gold_truth(log)
    source = DATA / 'documents.json'
    original = source.read_bytes()
    baseline = json.loads(original.decode('utf-8'))
    # Pause only the document DAG in the isolated verification window. Restore it
    # afterward; the CDC DAG continues running and the source DB is not edited.
    paused = sql("SELECT is_paused::text FROM dag WHERE dag_id='day28_documents'", 'airflow')
    check(paused in ('true','false'), 'Document DAG has not been loaded')
    compose('exec','-T','airflow','airflow','dags','pause','day28_documents',capture=True)
    owned_bytes = original
    fixture_id = 'DOC-HANDOFF-' + str(uuid.uuid4().int % 10**12)
    def write(documents):
        nonlocal owned_bytes
        check(source.read_bytes() == owned_bytes, 'Document source changed concurrently; refusing to overwrite it')
        owned_bytes = (json.dumps(documents, ensure_ascii=False, indent=2) + '\n').encode('utf-8')
        temporary = source.with_suffix('.handoff.tmp')
        temporary.write_bytes(owned_bytes)
        temporary.replace(source)
        document_steps()
    try:
        document_steps()
        expected = next(doc for doc in baseline if doc['category']=='credit' and 'phê duyệt' in doc['title'].lower())
        hits = tool_documents('search_documents', {'query':'Ai được phê duyệt hạn mức tín dụng?', 'top_k':5})
        log('Semantic top-5 via MCP/LiteLLM: ' + ', '.join(doc['doc_id'] for doc in hits))
        check(expected['id'] in {doc['doc_id'] for doc in hits}, 'Approval policy absent from semantic top-5')
        check(all(doc['min_role']=='viewer' for doc in hits), 'Viewer search leaked a restricted document')
        log('PASS semantic approval policy matches the source document')
        restricted = next(doc for doc in baseline if doc['min_role']=='analyst')
        check(not tool_documents('get_document', {'doc_id':restricted['id']}), 'Viewer ID lookup leaked analyst policy')
        visible = tool_documents('get_document', {'doc_id':restricted['id']}, 'analyst')
        check(any(doc['doc_id']==restricted['id'] for doc in visible), 'Analyst cannot read permitted policy')
        hidden_hits = tool_documents('search_documents', {'query':restricted['title'], 'top_k':12})
        check(all(doc['min_role']=='viewer' for doc in hidden_hits), 'Viewer semantic search leaked restricted payload')
        log('PASS viewer/analyst document access checked through MCP, including server-side search filtering')
        fixture = dict(id=fixture_id, title='Kiểm chứng bàn giao tài liệu ' + fixture_id,
                       category='ops', min_role='viewer', content='Phiên bản kiểm chứng ban đầu: đối soát thiết bị mỗi ngày.')
        write([*baseline, fixture])
        first = point(fixture_id)
        check(len(first)==1 and first[0]['payload']['content']==fixture['content'], 'New document missing from Qdrant')
        fixture['content'] = 'Phiên bản kiểm chứng đã sửa: đối soát thiết bị mỗi tuần và lưu biên bản.'
        write([*baseline, fixture])
        updated = point(fixture_id)
        check(len(updated)==1 and updated[0]['id']==first[0]['id'], 'Document update changed point identity or duplicated it')
        check(updated[0]['payload']['content']==fixture['content'], 'Qdrant retained old document content')
        via_mcp = tool_documents('get_document', {'doc_id':fixture_id})
        check(len(via_mcp)==1 and via_mcp[0]['content']==fixture['content'], 'MCP returned stale document revision')
        log('PASS document insert/update: stable Qdrant point ID, latest content visible through MCP')
        write(baseline)
        check(not point(fixture_id), 'Removed document remains in Qdrant')
        check(not tool_documents('get_document', {'doc_id':fixture_id}), 'MCP returned a deleted document')
        log('PASS document removal: absent from Qdrant and MCP ID lookup')
    finally:
        try:
            check(source.read_bytes() == owned_bytes, 'Source changed concurrently; automatic restore skipped')
            source.write_bytes(original)
            document_steps()
        finally:
            if paused == 'false':
                compose('exec','-T','airflow','airflow','dags','unpause','day28_documents',capture=True)
    check(source.read_bytes()==original, 'Document source not restored exactly')
    check(not point(fixture_id), 'Temporary document cleanup failed')
    log('PASS source bytes and original document collection restored; SHA256=' + hashlib.sha256(original).hexdigest())
    return True


if __name__ == '__main__':
    raise SystemExit(not verify('cp3-handoff.txt', validate))
