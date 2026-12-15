"""Policy files -> Delta -> contract -> Qdrant. All checkpoints live in the lake."""
import hashlib
import json
import logging
import math
import os
import re
import threading
import uuid
from datetime import datetime
from pathlib import Path

import duckdb
import httpx

from .contracts import evaluate
from .model import S, I
from .observability import now
from .storage import arrow

LOCK = threading.Lock()
LOG = logging.getLogger(__name__)
NAMESPACE = uuid.UUID('4c7cdf92-3fda-5e72-a21d-df00999d12c0')
TABLES = ['bronze/documents', 'silver/documents', 'quarantine/documents']
BRONZE = [('doc_id', S), ('revision', S), ('op', S), ('body_json', S),
          ('source_file', S), ('sequence', I), ('ingested_at', S), ('airflow_run_id', S)]
SILVER = [(n, S) for n in ('id', 'title', 'category', 'min_role', 'content', 'revision')]
QUARANTINE = [(n, S) for n in ('source_file', 'content_hash', 'raw_value', 'reason',
                              'quarantined_at', 'airflow_run_id')]


def invalid_constant(value):
    raise ValueError('Non-finite JSON number')


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)


def chunks(content):
    """Merge paragraphs up to 400 characters; split long ones at the last boundary."""
    pieces = []
    for paragraph in re.split(r'\n\s*\n', content):
        paragraph = paragraph.strip()
        while len(paragraph) > 400:
            ends = [m.end() for m in re.finditer(r'[.!?…](?=\s|$)', paragraph[:401]) if m.end() <= 400]
            cut = ends[-1] if ends else 0
            if not cut:
                spaces = list(re.finditer(r'\s+', paragraph[:400]))
                cut = spaces[-1].start() if spaces else 400
            pieces.append(paragraph[:cut].strip())
            paragraph = paragraph[cut:].strip()
        if paragraph:
            pieces.append(paragraph)
    merged = []
    for piece in pieces:
        if merged and len(merged[-1]) + 2 + len(piece) <= 400:
            merged[-1] += '\n\n' + piece
        else:
            merged.append(piece)
    return merged


class Documents:
    def __init__(self, pipeline, directory=None, contract_path=None, http=None):
        self.pipeline = pipeline
        self.lake = pipeline.lake
        self.directory = Path(directory or os.getenv('DOCS_DIR', '/docs-corpus'))
        self.contract_path = Path(contract_path or os.getenv('DOCUMENTS_CONTRACT_PATH', '/contracts/documents.yaml'))
        self.qdrant_url = os.getenv('QDRANT_URL', 'http://qdrant:6333').rstrip('/')
        self.litellm_url = os.getenv('LITELLM_URL', 'http://litellm:4000').rstrip('/')
        self.http = http or httpx.Client()

    def fault(self, point):
        self.pipeline.fault('docs_' + point)

    def contract_hash(self):
        return hashlib.sha256(self.contract_path.read_bytes()).hexdigest()

    def request(self, service, method, path, body=None, missing=False):
        url = self.qdrant_url if service == 'Qdrant' else self.litellm_url
        headers = ({'api-key': os.getenv('QDRANT_API_KEY', '')} if service == 'Qdrant' else
                   {'Authorization': 'Bearer ' + os.getenv('PIPELINE_LITELLM_KEY', '')})
        try:
            response = self.http.request(method, url + path, json=body, headers=headers,
                                         timeout=httpx.Timeout(180 if service == 'LiteLLM' else 30, connect=5))
        except httpx.HTTPError:
            raise self.error(502, service + ' request failed') from None
        # Never include response bodies, request headers or HTTP exception strings.
        if missing and response.status_code == 404:
            return None
        if not 200 <= response.status_code < 300:
            raise self.error(502, service + ' returned HTTP ' + str(response.status_code))
        try:
            return response.json()
        except ValueError:
            raise self.error(502, service + ' returned invalid JSON') from None

    def error(self, *args, **kwargs):
        from .pipeline import StepError
        return StepError(*args, **kwargs)

    def rows(self, name):
        return [] if self.lake.version(name) is None else self.lake.read(name).to_pylist()

    def latest(self):
        latest = {}
        for row in sorted(self.rows('bronze/documents'), key=lambda r: r['sequence']):
            latest[row['doc_id']] = row
        return latest

    def identity(self):
        return {'bronze_version': self.lake.version('bronze/documents'),
                'silver_version': self.lake.version('silver/documents'),
                'contract_hash': self.contract_hash()}

    def collection(self):
        return self.request('Qdrant', 'GET', '/collections/docs', missing=True)

    def count(self):
        return self.request('Qdrant', 'POST', '/collections/docs/points/count', {'exact': True})['result']['count']

    def unfinished(self):
        if self.lake.version('bronze/documents') is None:
            return False
        identity = self.identity()
        report = self.lake.get('contracts/documents.json') or {}
        # A rejected version must wait for a source/contract change, even during an outage.
        if report.get('ok') is False and all(report.get(k) == v for k, v in identity.items()):
            return False
        manifest = self.lake.get('manifests/documents.json') or {}
        if any(manifest.get(k) != v for k, v in identity.items()):
            return True
        try:
            return self.collection() is None or self.count() != manifest.get('points')
        except Exception:
            return True

    def docs_bronze(self, run_id):
        latest = self.latest()
        files = sorted(self.directory.glob('*.json'))
        if not files:
            if any(r['op'] != 'd' for r in latest.values()):
                raise self.error(409, 'Corpus directory is empty or missing; refusing to delete live documents')
            LOG.warning('Corpus directory is empty or missing: %s', self.directory)
            return {'changed': False, 'rows': 0, 'quarantined': 0,
                    'bronze_version': self.lake.version('bronze/documents')}
        seen = {p.stem for p in files}  # Broken files retain their previous version.
        known = {(r['source_file'], r['content_hash']) for r in self.rows('quarantine/documents')}
        good, bad = [], []
        sequence = max((r['sequence'] for r in latest.values()), default=-1)
        for path in files:
            raw, reason, document = b'', None, None
            try:
                raw = path.read_bytes()
            except OSError:
                reason = 'unreadable'
            if reason is None:
                try:
                    document = json.loads(raw.decode('utf-8'), parse_constant=invalid_constant)
                except (UnicodeError, ValueError):
                    reason = 'invalid_json'
            if reason is None:
                if not isinstance(document, dict):
                    reason = 'not_object'
                elif not isinstance(document.get('id'), str):
                    reason = 'invalid_id'
                elif document['id'] != path.stem:
                    reason = 'id_mismatch'
            if reason:
                digest = hashlib.sha256(raw).hexdigest()
                if (path.name, digest) not in known:
                    bad.append({'source_file': path.name, 'content_hash': digest,
                                'raw_value': raw.decode('utf-8', errors='replace'), 'reason': reason,
                                'quarantined_at': now(), 'airflow_run_id': run_id})
                continue
            body = canonical(document)
            revision = hashlib.sha256(body.encode()).hexdigest()
            previous = latest.get(document['id'])
            if previous is None or previous['revision'] != revision or previous['op'] == 'd':
                good.append({'doc_id': document['id'], 'revision': revision, 'op': 'u',
                             'body_json': body, 'source_file': path.name})
        for doc_id, row in sorted(latest.items()):
            if doc_id not in seen and row['op'] != 'd':
                good.append({k: row[k] for k in ('doc_id', 'revision', 'body_json', 'source_file')})
                good[-1]['op'] = 'd'
        if bad:
            self.lake.write('quarantine/documents', arrow(bad, QUARANTINE), append=True)
            for row in bad:
                self.pipeline.metrics.quarantined.labels('documents', row['reason']).inc()
        self.fault('after_quarantine')
        if good:
            for row in good:
                sequence += 1
                row.update(sequence=sequence, ingested_at=now(), airflow_run_id=run_id)
            self.lake.write('bronze/documents', arrow(good, BRONZE), append=True)
        self.fault('after_bronze')
        return {'changed': bool(good) or self.unfinished(), 'rows': len(good), 'quarantined': len(bad),
                'bronze_version': self.lake.version('bronze/documents')}

    def docs_silver(self, run_id):
        if self.lake.version('bronze/documents') is None:
            raise self.error(409, 'Documents Bronze is not ready')
        rows = []
        for doc_id, row in sorted(self.latest().items()):
            if row['op'] == 'd':
                continue
            document = json.loads(row['body_json'])
            values = {k: document.get(k) if isinstance(document.get(k), str) else None for k, _ in SILVER}
            rows.append({**values, 'revision': row['revision']})
        changed = self.lake.write('silver/documents', arrow(rows, SILVER))
        self.fault('after_silver')
        self.lake.put('silver/documents.json', self.identity())
        self.fault('after_silver_proof')
        return {'changed': changed, **self.identity()}

    def current_silver(self):
        identity = self.identity()
        proof = self.lake.get('silver/documents.json') or {}
        if (identity['silver_version'] is None or
                any(proof.get(k) != identity[k] for k in ('bronze_version', 'silver_version'))):
            raise self.error(409, 'Documents Silver must be built from current Bronze')
        return identity

    def docs_contract(self, run_id):
        identity = self.current_silver()
        with duckdb.connect() as connection:
            connection.execute('SET threads=2')
            connection.register('documents', self.lake.read('silver/documents'))
            contract_hash, checks, failed = evaluate(self.contract_path, connection)
        report = {**identity, 'contract_hash': contract_hash, 'ok': not failed, 'checks': checks,
                  'failed': failed, 'airflow_run_id': run_id, 'checked_at': now()}
        object_id = datetime.now().strftime('%Y%m%d') + '/' + uuid.uuid4().hex + '.json'
        self.lake.put('contracts/documents/reports/' + object_id, report)
        self.fault('after_contract_report')
        if failed:
            self.lake.put('quarantine/documents_contract/' + object_id, report)
            self.fault('after_contract_quarantine')
        self.lake.put('contracts/documents.json', report)
        self.fault('after_contract_latest')
        self.pipeline.metrics.docs_contract.set(int(not failed))
        if failed:
            raise self.error(422, 'Data contract failed', failed=failed)
        return {'changed': False, **report}

    def approved(self):
        identity = self.current_silver()
        report = self.lake.get('contracts/documents.json') or {}
        if not report.get('ok') or any(report.get(k) != v for k, v in identity.items()):
            raise self.error(409, 'Current documents Silver and contract require a successful contract check')
        return identity

    def ensure_collection(self):
        info = self.collection()
        if info is None:
            self.request('Qdrant', 'PUT', '/collections/docs', {'vectors': {'size': 384, 'distance': 'Cosine'}})
            self.fault('after_collection')
            info = self.collection()
        result = info['result']
        vectors = result['config']['params']['vectors']
        if not isinstance(vectors, dict) or vectors.get('size') != 384 or vectors.get('distance') != 'Cosine':
            raise self.error(409, 'Qdrant docs collection must use 384 dimensions and Cosine; refusing to replace it')
        for field in ('doc_id', 'category', 'min_role'):
            schema = result.get('payload_schema', {}).get(field)
            if schema and schema.get('data_type') != 'keyword':
                raise self.error(409, 'Qdrant docs payload index must be keyword: ' + field)
            if not schema:
                self.request('Qdrant', 'PUT', '/collections/docs/index?wait=true',
                             {'field_name': field, 'field_schema': 'keyword'})
                self.fault('after_index_' + field)

    def docs_embed(self, run_id):
        identity = self.approved()
        if not self.unfinished():
            return {'changed': False, **(self.lake.get('manifests/documents.json') or {})}
        documents = self.rows('silver/documents')
        points, inputs = [], []
        for document in documents:
            for index, text in enumerate(chunks(document['content'])):
                chunk_id = document['id'] + '#' + str(index)
                payload = {k: document[k] for k in ('title', 'category', 'min_role')}
                payload.update(doc_id=document['id'], chunk_index=index, chunk_id=chunk_id, text=text)
                points.append({'id': str(uuid.uuid5(NAMESPACE, chunk_id)), 'payload': payload})
                inputs.append(document['title'] + '\n' + text)
        # Complete and validate EVERY embedding before the first Qdrant mutation.
        for start in range(0, len(inputs), 16):
            batch = inputs[start:start + 16]
            response = self.request('LiteLLM', 'POST', '/v1/embeddings', {'model': 'embed', 'input': batch})
            data = response.get('data') if isinstance(response, dict) else None
            if (not isinstance(data, list) or len(data) != len(batch) or
                    any(not isinstance(d, dict) or type(d.get('index')) is not int for d in data) or
                    sorted(d['index'] for d in data) != list(range(len(batch)))):
                raise self.error(502, 'LiteLLM embedding count or indexes are invalid')
            for offset, item in enumerate(sorted(data, key=lambda d: d['index'])):
                vector = item.get('embedding')
                if (not isinstance(vector, list) or len(vector) != 384 or
                        any(type(v) not in (int, float) or not math.isfinite(v) for v in vector)):
                    raise self.error(502, 'LiteLLM embedding must contain 384 finite numbers')
                points[start + offset]['vector'] = vector
        self.ensure_collection()
        for start in range(0, len(points), 64):
            self.request('Qdrant', 'PUT', '/collections/docs/points?wait=true', {'points': points[start:start + 64]})
            self.fault('after_upsert')
        wanted = {p['id'] for p in points}
        stale, offset = [], None
        while True:
            body = {'limit': 256, 'with_payload': False, 'with_vector': False}
            if offset is not None:
                body['offset'] = offset
            page = self.request('Qdrant', 'POST', '/collections/docs/points/scroll', body)['result']
            stale.extend(p['id'] for p in page['points'] if str(p['id']) not in wanted)
            offset = page.get('next_page_offset')
            if offset is None:
                break
        for start in range(0, len(stale), 256):
            self.request('Qdrant', 'POST', '/collections/docs/points/delete?wait=true', {'points': stale[start:start + 256]})
            self.fault('after_delete')
        if self.count() != len(points):
            raise self.error(502, 'Qdrant exact point count does not match documents')
        manifest = {**identity, 'documents': len(documents), 'points': len(points), 'embedded_at': now()}
        self.lake.put('manifests/documents.json', manifest)
        self.fault('after_manifest')
        return {'changed': True, **manifest}
