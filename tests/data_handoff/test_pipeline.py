"""Regression tests using real local Delta tables and DuckDB; remote IO is stubbed."""
import copy
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
import uuid
from unittest.mock import patch

import pyarrow as pa
from fastapi import HTTPException

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services"))
with patch.dict(os.environ, {"S3_PASSWORD": "unit-test-placeholder"}):
    import pipeline
import common


class PipelineRegression(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.metadata = {}
        for target, value in (
            ("lake_root", Path(temp.name).as_posix()), ("opts", {}),
            ("get", lambda key: copy.deepcopy(self.metadata.get(key, {}))),
            ("put", lambda key, value: self.metadata.__setitem__(key, copy.deepcopy(value))),
        ):
            mock = patch.object(pipeline, target, value)
            mock.start()
            self.addCleanup(mock.stop)
        self.schemas = {
            "accounts": pa.schema([(n, pa.int64() if n == 'credit_vnd' else pa.string()) for n in
                ('id','display_name','region','segment','status','credit_vnd','updated_at')]),
            "orders": pa.schema([(n, pa.int64() if n == 'amount_vnd' else pa.string()) for n in
                ('id','account_id','amount_vnd','status','updated_at')]),
            "credit_requests": pa.schema([(n, pa.int64() if n == 'requested_vnd' else pa.string()) for n in
                ('id','account_id','requested_vnd','reason','status','idempotency_key','updated_at')]),
        }
        timestamp = '2026-12-15T00:00:00Z'
        self.data = {
            'accounts': [dict(id=f'C-{i}', display_name=f'Khách thử {i}', region='Hà Nội', segment='sme',
                             status='active', credit_vnd=i*1_000_000, updated_at=timestamp) for i in (1,2,3)],
            'orders': [dict(id=f'O-{i}', account_id='C-1' if i<3 else 'C-2', amount_vnd=i*1_000_000,
                           status=('confirmed','paid','draft')[i-1], updated_at=timestamp) for i in (1,2,3)],
            'credit_requests': [dict(id=f'R-{i}', account_id='C-1' if i<3 else 'C-2', requested_vnd=1_000_000,
                                    status='submitted' if i<3 else 'approved', reason='Bổ sung thiết bị',
                                    idempotency_key=f'test-key-{i}', updated_at=timestamp) for i in (1,2,3)],
        }
        for name in self.data:
            self.write(name)
        pipeline.save('bronze/cdc', [dict(topic='vin.crm.accounts', offset_id=0, key_id='C-1', op='r',
                                          after_json=json.dumps(self.data['accounts'][0]), source_ms=1)])

    def write(self, name):
        pipeline.save('silver/' + name, pa.Table.from_pylist(self.data[name], schema=self.schemas[name]))

    def test_gold_totals_counts_and_customer_without_transactions(self):
        pipeline.contract('cdc', 'unit')
        result = pipeline.gold()
        facts = {r['account_id']: r for r in pipeline.rows('gold/account_facts')}
        self.assertEqual(len(facts), 3)
        for account_id, fact in facts.items():
            orders = [r for r in self.data['orders'] if r['account_id']==account_id and r['status'] in ('confirmed','paid')]
            self.assertEqual(fact['confirmed_total_vnd'], sum(r['amount_vnd'] for r in orders))
            self.assertEqual(fact['confirmed_orders'], len(orders))
            self.assertEqual(fact['open_requests'], sum(r['account_id']==account_id and r['status']=='submitted'
                                                      for r in self.data['credit_requests']))
        self.assertEqual(facts['C-3']['confirmed_total_vnd'], 0)
        region = pipeline.rows('gold/region_summary')[0]
        self.assertEqual(region['accounts'], len(facts))
        self.assertEqual(region['confirmed_total_vnd'], sum(r['confirmed_total_vnd'] for r in facts.values()))
        self.assertFalse(pipeline.gold()['changed'])
        self.assertEqual(pipeline.current('gold/account_facts'), result['gold_version'])

    def test_contract_rejects_nulls_and_blocks_previous_validation(self):
        pipeline.contract('cdc', 'valid')
        for name, field, expected in (
            ('accounts','segment','segment'), ('accounts','status','status'),
            ('accounts','credit_vnd','credit_nonnegative'), ('accounts','updated_at','accounts_timestamp'),
            ('orders','amount_vnd','order_amount'), ('orders','status','order_status'),
            ('credit_requests','reason','request_reason'), ('credit_requests','requested_vnd','amount'),
            ('credit_requests','idempotency_key','idempotency_length'),
        ):
            with self.subTest(table=name, field=field):
                original = self.data[name][0][field]
                self.data[name][0][field] = None
                self.write(name)
                with self.assertRaises(HTTPException) as error:
                    pipeline.contract('cdc', 'invalid')
                self.assertEqual(error.exception.status_code, 422)
                self.assertIn(expected, error.exception.detail['failed'])
                with self.assertRaises(HTTPException):
                    pipeline.gold()
                self.data[name][0][field] = original
                self.write(name)
                pipeline.contract('cdc', 'restored')

    def document(self, number, content='Chính sách thử nghiệm'):
        return dict(id=f'DOC-TEST-{number:02}', title='Tài liệu', category='credit', min_role='viewer', content=content)

    def ingest(self, documents):
        with patch.object(pipeline, 'documents', return_value=documents):
            result = pipeline.docs_bronze()
            pipeline.docs_silver()
        return result

    def test_duplicate_document_ids_are_rejected_instead_of_dropped(self):
        self.ingest([self.document(1), self.document(1)])
        with self.assertRaises(HTTPException) as error:
            pipeline.contract('docs', 'duplicates')
        self.assertIn('unique_ids', error.exception.detail['failed'])
        self.assertTrue(any(key.startswith('quarantine/') for key in self.metadata))

    def test_empty_documents_have_schema_and_fail_contract_cleanly(self):
        self.ingest([])
        self.assertEqual(pipeline.delta('silver/documents').to_pyarrow_table().column_names,
                         pipeline.DOCUMENT_SCHEMA.names)
        with self.assertRaises(HTTPException) as error:
            pipeline.contract('docs', 'empty')
        self.assertIn('documents_present', error.exception.detail['failed'])

    def test_reverting_document_revision_does_not_duplicate_bronze(self):
        original, changed = [self.document(1)], [self.document(1, 'Bản cập nhật')]
        self.ingest(original)
        self.ingest(changed)
        self.ingest(original)
        pipeline.contract('docs', 'reverted')
        self.assertEqual(len(pipeline.rows('bronze/documents')), 2)
        self.assertEqual(pipeline.rows('silver/documents'), original)

    def test_document_removal_sends_stale_point_to_qdrant_delete(self):
        calls = []
        def qdrant(method, path='', data=None, allowed=(200,)):
            calls.append((method,path,data))
            return {'config': {}} if method=='GET' else True
        with patch.object(pipeline, 'qdrant', side_effect=qdrant), patch.object(
                pipeline, 'embed', side_effect=lambda inputs: [[0.1]*384 for _ in inputs]):
            self.ingest([self.document(1), self.document(2)])
            pipeline.contract('docs','first')
            pipeline.docs_embed()
            old_ids = set(self.metadata[pipeline.docstate]['ids'])
            self.ingest([self.document(1)])
            pipeline.contract('docs','removed')
            pipeline.docs_embed()
        deleted = next(data['points'] for method,path,data in calls if path.startswith('/points/delete'))
        self.assertEqual(set(deleted), old_ids-set(self.metadata[pipeline.docstate]['ids']))

    def test_lineage_identifies_datasets_versions_and_facet_metadata(self):
        pipeline.contract('cdc','lineage')
        pipeline.gold()
        pipeline.lineage('gold','unit-run',str(uuid.uuid4()),'COMPLETE',3)
        event = next(value for key,value in self.metadata.items() if key.startswith('lineage/'))
        self.assertEqual({item['name'] for item in event['inputs']},
                         {'silver/accounts','silver/orders','silver/credit_requests'})
        self.assertEqual(event['outputs'][0]['outputFacets']['outputStatistics']['rowCount'],3)
        self.assertEqual(event['outputs'][1]['outputFacets']['outputStatistics']['rowCount'],1)
        self.assertTrue(event['schemaURL'].endswith('#/$defs/RunEvent'))
        for item in [event['run'], *event['inputs'], *event['outputs']]:
            for facet in item['facets'].values():
                self.assertIn('_producer',facet)
                self.assertIn('_schemaURL',facet)


class EmbeddingRegression(unittest.TestCase):
    def test_out_of_order_embeddings_are_aligned_by_index(self):
        from unittest.mock import Mock
        response = Mock()
        response.raise_for_status.return_value = response
        response.json.return_value = {'data':[{'index':1,'embedding':[0.2]*384}, {'index':0,'embedding':[0.1]*384}]}
        with patch.object(common.httpx, 'post', return_value=response), patch.dict('os.environ', {'EMBED_KEY':'unit-test-key'}):
            self.assertEqual(common.embed(['first','second'])[0], [0.1]*384)
            response.json.return_value['data'][0]['index'] = 0
            with self.assertRaises(ValueError):
                common.embed(['first','second'])
