"""Real Delta and contract SQL; only the two HTTP services are fake."""
import copy
import json
import shutil
import uuid
from pathlib import Path

import httpx
import pytest

from app.documents import chunks, NAMESPACE, LOCK as DOCS_LOCK, TABLES
from app.main import create_app
from app.pipeline import Pipeline, StepError, LOCK
from app.storage import Lake
from conftest import ApiClient, ROOT, run_all

FIELDS = {'doc_id', 'title', 'category', 'min_role', 'chunk_index', 'chunk_id', 'text'}
STEPS = ('docs_bronze', 'docs_silver', 'docs_contract', 'docs_embed')


class Peers:
    def __init__(self):
        self.exists = False
        self.points = {}
        self.schema = {}
        self.vectors = {'size': 384, 'distance': 'Cosine'}
        self.calls = []
        self.embedding_error = None
        self.embedding_error_at = 1
        self.embedding_calls = 0
        self.count_error = False
        self.down = False

    def handle(self, request):
        assert request.extensions['timeout']['connect'] > 0
        path, method = request.url.path, request.method
        body = json.loads(request.content) if request.content else None
        self.calls.append((method, path, body))
        if self.down:
            raise httpx.ConnectError('secret headers must not appear', request=request)
        def response(value, status=200):
            return httpx.Response(status, json=value)
        if path == '/v1/embeddings':
            assert body['model'] == 'embed' and len(body['input']) <= 16
            self.embedding_calls += 1
            if self.embedding_error == 'http' and self.embedding_calls >= self.embedding_error_at:
                return response({'error': 'secret response'}, 500)
            data = [{'index': i, 'embedding': [float(i + 1)] * 384} for i in range(len(body['input']))]
            if self.embedding_error == 'count':
                data.pop()
            if self.embedding_error == 'index':
                data[0]['index'] = 100
            if self.embedding_error == 'dimension':
                data[0]['embedding'].pop()
            if self.embedding_error == 'finite':
                # Infinity cannot be encoded by httpx.Response(json=...).
                return httpx.Response(200, content=json.dumps({'data': [{'index': 0, 'embedding': [float('inf')]*384}]}))
            return response({'data': list(reversed(data))})
        if path == '/collections/docs':
            if method == 'PUT':
                self.exists = True
            if not self.exists:
                return response({}, 404)
            return response({'result': {'config': {'params': {'vectors': self.vectors}}, 'payload_schema': self.schema}})
        if not self.exists:
            return response({}, 404)
        if path.endswith('/index'):
            assert request.url.params['wait'] == 'true'
            self.schema[body['field_name']] = {'data_type': body['field_schema']}
            return response({'result': True})
        if path.endswith('/count'):
            assert body == {'exact': True}
            return response({'result': {'count': len(self.points) + int(self.count_error)}})
        if path.endswith('/scroll'):
            # Deliberately tiny pages exercise the real pagination loop.
            keys = sorted(self.points, key=str)
            start = keys.index(body['offset']) if 'offset' in body else 0
            page = keys[start:start + 2]
            return response({'result': {'points': [{'id': k} for k in page],
                'next_page_offset': keys[start+2] if start+2 < len(keys) else None}})
        if path.endswith('/delete'):
            assert request.url.params['wait'] == 'true'
            for key in body['points']:
                self.points.pop(key, None)
            return response({'result': True})
        if path.endswith('/points') and method == 'PUT':
            assert request.url.params['wait'] == 'true'
            for point in body['points']:
                self.points[point['id']] = copy.deepcopy(point)
            return response({'result': True})
        raise AssertionError((method, path))


@pytest.fixture
def docs(tmp_path):
    directory = tmp_path / 'corpus'
    shutil.copytree(Path(__file__).parent / 'fixtures/docs', directory)
    contract = tmp_path / 'documents.yaml'
    contract.write_bytes((ROOT / 'contracts/documents.yaml').read_bytes())
    peers = Peers()
    p = Pipeline(Lake(str(tmp_path / 'lake')), docs_dir=directory, documents_contract_path=contract,
                 http=httpx.Client(transport=httpx.MockTransport(peers.handle)))
    return p, peers


def flow(p):
    return {step: p.execute(step, 'documents-test') for step in STEPS}


def edit(p, id='DOC-CREDIT-01', **values):
    path = p.documents.directory / (id + '.json')
    document = json.loads(path.read_text())
    document.update(values)
    path.write_text(json.dumps(document, ensure_ascii=False))
    return path


def restart(p):
    return Pipeline(p.lake, docs_dir=p.documents.directory, documents_contract_path=p.documents.contract_path,
                    http=p.documents.http)


def test_payload_chunk_ids_embedding_input_idle_tables_lineage(docs):
    p, peer = docs
    flow(p)
    expected = {}
    inputs = []
    for document in p.lake.read('silver/documents').to_pylist():
        for index, text in enumerate(chunks(document['content'])):
            cid = document['id'] + '#' + str(index)
            expected[str(uuid.uuid5(NAMESPACE, cid))] = (document, index, text)
            inputs.append(document['title'] + '\n' + text)
    assert len(expected) > 3
    assert set(expected) == set(peer.points)
    for key, point in peer.points.items():
        doc, index, text = expected[key]
        payload = point['payload']
        assert set(payload) == FIELDS
        assert payload == {**{k: doc[k] for k in ('title', 'category', 'min_role')}, 'doc_id': doc['id'],
                           'chunk_index': index, 'chunk_id': doc['id']+'#'+str(index), 'text': text}
        assert len(point['vector']) == 384
    assert [s for _, path, body in peer.calls if path == '/v1/embeddings' for s in body['input']] == inputs
    assert set(peer.schema) == {'doc_id', 'category', 'min_role'}
    assert all(peer.schema[k]['data_type'] == 'keyword' for k in peer.schema)
    versions = {n: p.lake.version(n) for n in TABLES}
    events = p.lake.lineage(200)
    embed = next(e for e in events if e['job']['name']=='docs_embed' and e['eventType']=='COMPLETE')
    assert embed['outputs'][0]['namespace'] == p.documents.qdrant_url
    assert embed['outputs'][0]['name'] == 'docs'
    assert embed['outputs'][0]['outputFacets']['outputStatistics']['rowCount'] == len(expected)
    calls = len([c for c in peer.calls if c[1]=='/v1/embeddings'])
    assert not p.execute('docs_bronze', 'idle')['changed']
    assert events == p.lake.lineage(200)
    assert not p.execute('docs_embed', 'idle')['changed']
    assert calls == len([c for c in peer.calls if c[1]=='/v1/embeddings'])
    assert versions == {n: p.lake.version(n) for n in TABLES}
    with ApiClient(create_app(p, 'token')) as client:
        tables = client.get('/tables', headers={'Authorization':'Bearer token'}).json()
        assert set(TABLES) <= tables.keys()


def test_revert_deletion_shrink_and_tightened_role(docs):
    p, peer = docs
    path = p.documents.directory / 'DOC-CREDIT-01.json'
    original = path.read_bytes()
    flow(p)
    old_revision = p.documents.latest()['DOC-CREDIT-01']['revision']
    edit(p, content='Nội dung B.')
    flow(p)
    path.write_bytes(original)
    flow(p)
    rows = sorted((r for r in p.lake.read('bronze/documents').to_pylist() if r['doc_id']=='DOC-CREDIT-01'), key=lambda r: r['sequence'])
    assert len(rows) == 3 and rows[0]['revision'] == rows[-1]['revision'] == old_revision
    assert [r['sequence'] for r in rows] == sorted(r['sequence'] for r in rows)
    edit(p, content='Chỉ còn một đoạn ngắn.', min_role='analyst')
    flow(p)
    credit = [v for v in peer.points.values() if v['payload']['doc_id']=='DOC-CREDIT-01']
    assert len(credit) == 1 and credit[0]['payload']['min_role'] == 'analyst'
    path.unlink()
    flow(p)
    assert all(v['payload']['doc_id']!='DOC-CREDIT-01' for v in peer.points.values())
    assert p.documents.latest()['DOC-CREDIT-01']['op'] == 'd'


@pytest.mark.parametrize('raw,reason', [(b'\xff','invalid_json'), (b'{','invalid_json'),
    (b'[]','not_object'), (b'{}','invalid_id'), (b'{"id":12}','invalid_id'),
    (b'{"id":"DOC-OTHER-01"}','id_mismatch')])
def test_broken_keeps_previous_and_quarantine_restores(docs, raw, reason):
    p, peer = docs
    flow(p)
    before = copy.deepcopy(peer.points)
    path = p.documents.directory / 'DOC-CREDIT-01.json'
    path.write_bytes(raw)
    result = p.execute('docs_bronze', 'broken')
    assert not result['changed'] and result['quarantined'] == 1
    assert not p.execute('docs_bronze', 'again')['quarantined']
    flow(p)
    assert peer.points == before
    restored = restart(p)
    assert restored.metrics.quarantined.labels('documents', reason)._value.get() == 1
    assert p.lake.read('quarantine/documents').num_rows == 1


def test_empty_missing_corpus_safe(docs, caplog):
    p, peer = docs
    files = list(p.documents.directory.glob('*.json'))
    contents = [(f, f.read_bytes()) for f in files]
    for f in files:
        f.unlink()
    assert not p.execute('docs_bronze', 'empty')['changed']
    p.documents.directory.rmdir()
    assert not p.execute('docs_bronze', 'missing')['changed']
    assert 'empty or missing' in caplog.text
    p.documents.directory.mkdir()
    for f, content in contents:
        f.write_bytes(content)
    flow(p)
    before = copy.deepcopy(peer.points)
    for f in files:
        f.unlink()
    with pytest.raises(StepError, match='refusing') as error:
        p.execute('docs_bronze', 'bad-mount')
    assert error.value.status == 409
    assert peer.points == before and p.lake.version('bronze/documents') == 0


@pytest.mark.parametrize('field,value,check', [('min_role','owner','documents_min_role'),
    ('category','unknown','documents_category'), ('content',42,'documents_required_strings'),
    ('title',' ','documents_required_strings'), ('content','\n\t ','documents_required_strings')])
def test_contract_fail_fix_and_guards(docs, field, value, check):
    p, peer = docs
    flow(p)
    before = copy.deepcopy(peer.points)
    edit(p, **{field: value})
    p.execute('docs_bronze', 'bad')
    with pytest.raises(StepError) as err:
        p.execute('docs_embed', 'stale')
    assert err.value.status == 409
    p.execute('docs_silver', 'bad')
    if field == 'content' and not isinstance(value, str):
        assert next(r for r in p.lake.read('silver/documents').to_pylist() if r['id']=='DOC-CREDIT-01')['content'] is None
    with ApiClient(create_app(p, 'token')) as client:
        response = client.post('/steps/docs_contract', json={'airflow_run_id':'bad'}, headers={'Authorization':'Bearer token'})
    assert response.status_code == 422
    assert response.json()['message'] == 'Data contract failed'
    assert any(c['name']==check for c in response.json()['failed'])
    assert p.lake.children('quarantine/documents_contract')
    assert not p.execute('docs_bronze', 'rejected')['changed']
    peer.down = True
    assert not p.execute('docs_bronze', 'rejected-outage')['changed']
    peer.down = False
    assert restart(p).metrics.docs_contract._value.get() == 0
    with pytest.raises(StepError):
        p.execute('docs_embed', 'unapproved')
    assert peer.points == before
    fixture = Path(__file__).parent / 'fixtures/docs/DOC-CREDIT-01.json'
    (p.documents.directory / fixture.name).write_bytes(fixture.read_bytes())
    flow(p)
    assert p.metrics.docs_contract._value.get() == 1
    p.documents.contract_path.write_text(p.documents.contract_path.read_text()+'\n# change\n')
    assert p.execute('docs_bronze', 'new-contract')['changed']
    with pytest.raises(StepError):
        p.execute('docs_embed', 'old-contract')
    flow(p)


@pytest.mark.parametrize('problem', ['http', 'dimension', 'count', 'index', 'finite'])
def test_embedding_failure_does_not_touch_qdrant(docs, problem, monkeypatch):
    p, peer = docs
    flow(p)
    before = copy.deepcopy(peer.points)
    edit(p, content='Văn bản mới.')
    for step in STEPS[:-1]:
        p.execute(step, 'changed')
    peer.embedding_error = problem
    peer.embedding_calls = 0
    monkeypatch.setenv('PIPELINE_LITELLM_KEY', 'SECRET-KEY')
    mark = len(peer.calls)
    with pytest.raises(StepError) as error:
        p.execute('docs_embed', 'failure')
    assert error.value.status == 502
    assert 'SECRET' not in str(error.value) and 'secret response' not in str(error.value)
    assert peer.points == before
    assert all(method not in ('PUT','DELETE') and not path.endswith('/delete') for method,path,_ in peer.calls[mark:])
    peer.embedding_error = None
    flow(p)


@pytest.mark.parametrize('point', ['after_quarantine','after_bronze','after_silver','after_silver_proof',
    'after_contract_report','after_contract_latest','after_collection','after_index_doc_id',
    'after_index_category','after_index_min_role','after_upsert','after_delete','after_manifest'])
def test_crash_after_durable_write_heals(docs, point):
    p, peer = docs
    (p.documents.directory / 'broken.json').write_text('{')
    # Existing stale points exercise deletion and scrolling across pages.
    peer.points = {str(uuid.uuid4()): {'id': 'stale'} for _ in range(5)}
    peer.points[123] = {'id': 123}
    def fault(where):
        if where == 'docs_' + point:
            raise RuntimeError('crash')
    p.fault = fault
    with pytest.raises(RuntimeError, match='crash'):
        flow(p)
    p = restart(p)
    flow(p)
    assert p.lake.version('bronze/documents') == 0
    assert p.lake.read('quarantine/documents').num_rows == 1
    assert p.lake.get('manifests/documents.json')['points'] == len(peer.points)
    assert all(set(v['payload']) == FIELDS for v in peer.points.values())
    assert not p.execute('docs_bronze', 'idle')['changed']


def test_failed_contract_quarantine_crash_heals(docs):
    p, peer = docs
    edit(p, min_role='bad')
    def fault(where):
        if where == 'docs_after_contract_quarantine':
            raise RuntimeError('crash')
    p.fault = fault
    with pytest.raises(RuntimeError):
        flow(p)
    p = restart(p)
    assert p.execute('docs_bronze', 'resume')['changed']
    with pytest.raises(StepError) as error:
        flow(p)
    assert error.value.status == 422 and not peer.exists


def test_reset_wrong_collection_count_outage(docs):
    p, peer = docs
    flow(p)
    original = copy.deepcopy(peer.points)
    peer.exists = False
    peer.points = {}
    peer.schema = {}
    assert p.execute('docs_bronze', 'reset')['changed']
    flow(p)
    assert peer.points == original
    peer.count_error = True
    assert p.execute('docs_bronze', 'bad-count')['changed']
    with pytest.raises(StepError, match='exact point count'):
        p.execute('docs_embed', 'bad-count')
    peer.count_error = False
    peer.points.pop(next(iter(peer.points)))
    peer.vectors = None
    with pytest.raises(StepError, match='refusing to replace'):
        p.execute('docs_embed', 'no-dense-vector')
    peer.vectors = {'size':768, 'distance':'Cosine'}
    with pytest.raises(StepError, match='refusing to replace'):
        p.execute('docs_embed', 'wrong-size')
    peer.vectors = {'size':384, 'distance':'Dot'}
    with pytest.raises(StepError, match='Cosine'):
        p.execute('docs_embed', 'wrong-distance')
    peer.vectors['distance'] = 'Cosine'
    peer.down = True
    assert p.execute('docs_bronze', 'outage')['changed']
    with pytest.raises(StepError, match='request failed'):
        p.execute('docs_embed', 'outage')
    peer.down = False
    flow(p)


def test_batches_all_validate_before_first_qdrant_write(docs):
    p, peer = docs
    edit(p, content='\n\n'.join('Đoạn '+str(i)+' '+('a'*390) for i in range(35)))
    flow(p)
    calls = [(path, body) for _,path,body in peer.calls if path=='/v1/embeddings']
    assert len(calls) == 3
    assert len(calls[0][1]['input']) == 16
    before = copy.deepcopy(peer.points)
    edit(p, title='Tiêu đề thay đổi')
    for step in STEPS[:-1]:
        p.execute(step, 'second-batch')
    peer.embedding_error, peer.embedding_error_at, peer.embedding_calls = 'http', 2, 0
    mark = len(peer.calls)
    with pytest.raises(StepError):
        p.execute('docs_embed', 'second-batch-failed')
    assert peer.embedding_calls == 2 and peer.points == before
    assert not any(method == 'PUT' or path.endswith('/delete') for method,path,_ in peer.calls[mark:])


def test_locks_independent_and_crm_guards_untouched(docs, pipeline):
    p, peer = docs
    # Real CRM tables and objects in the same lake.
    p.kafka, p.serving, p.cdc_probe, p.contract_path = pipeline.kafka, pipeline.serving, pipeline.cdc_probe, pipeline.contract_path
    run_all(p)
    names = ('contracts/latest.json','manifests/latest.json','manifests/pending.json','silver/latest.json','gold/latest.json')
    before = {n: p.lake.get(n) for n in names}
    crm_tables = [n for n in p.tables() if n not in TABLES]
    versions = {n: p.lake.version(n) for n in crm_tables}
    LOCK.acquire()
    try:
        flow(p)
    finally:
        LOCK.release()
    DOCS_LOCK.acquire()
    try:
        assert not p.execute('bronze', 'crm-during-embed')['changed']
        with pytest.raises(StepError) as error:
            p.execute('docs_bronze', 'concurrent-docs')
        assert error.value.status == 409
    finally:
        DOCS_LOCK.release()
    assert before == {n:p.lake.get(n) for n in names}
    assert versions == {n:p.lake.version(n) for n in crm_tables}
    assert p.approved()['ok']
    p.publish('still-safe')


def test_chunk_boundaries():
    assert chunks(' \n\n ') == []
    assert chunks('Một đoạn.\n\nĐoạn hai.') == ['Một đoạn.\n\nĐoạn hai.']
    assert chunks('a'*400+'\n\n'+'b') == ['a'*400, 'b']
    assert chunks('a'*250+'. '+ 'b'*200) == ['a'*250+'.', 'b'*200]
    assert chunks('a'*250+' '+ 'b'*200) == ['a'*250, 'b'*200]
    assert chunks('x'*801) == ['x'*400, 'x'*400, 'x']
    assert chunks('a'*398+'.b'+'c'*20) == ['a'*398+'.b', 'c'*20]
    assert all(0 < len(s) <= 400 for s in chunks('a'*400+'. '+'b'*400))


def test_id_format_and_empty_contract_keep_index(docs):
    p, peer = docs
    flow(p)
    before = copy.deepcopy(peer.points)
    path = p.documents.directory / 'DOC-BAD-1.json'
    source = json.loads((p.documents.directory / 'DOC-CREDIT-01.json').read_text())
    source['id'] = path.stem
    path.write_text(json.dumps(source))
    with pytest.raises(StepError) as error:
        flow(p)
    assert any(c['name']=='documents_id_format' for c in error.value.body['failed'])
    assert peer.points == before
    path.unlink()
    # A remaining broken file allows testing deletion-to-empty separately from
    # the missing-mount guard; the non-empty contract still protects Qdrant.
    for path in p.documents.directory.glob('*.json'):
        path.unlink()
    (p.documents.directory / 'broken.json').write_text('{')
    with pytest.raises(StepError) as error:
        flow(p)
    assert any(c['name']=='documents_non_empty' for c in error.value.body['failed'])
    assert peer.points == before


def test_canonical_revision_and_readded_document(docs):
    p, peer = docs
    flow(p)
    path = p.documents.directory / 'DOC-CREDIT-01.json'
    document = json.loads(path.read_text())
    path.write_text(json.dumps(dict(reversed(list(document.items()))), ensure_ascii=True, indent=4))
    assert not p.execute('docs_bronze', 'format-only')['changed']
    original = path.read_bytes()
    path.unlink()
    flow(p)
    path.write_bytes(original)
    flow(p)
    assert p.documents.latest()[path.stem]['op'] == 'u'
    assert any(point['payload']['doc_id']==path.stem for point in peer.points.values())
