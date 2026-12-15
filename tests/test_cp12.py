import csv
import hashlib
import json
import io
import os
from contextlib import redirect_stdout
from pathlib import Path
import stat
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from generate import CAPS, MILLION, TABLES, generate
import init_env
from register import CONFIG


class Fixtures(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name)
        self.manifest = generate(309, self.path)

    def rows(self, table):
        with (self.path / f"{table}.csv").open(encoding="utf-8", newline="") as file:
            return list(csv.reader(file))

    def test_reproducible(self):
        again = generate(309, self.path / "copy")
        self.assertEqual(self.manifest, again)
        for name, sha in again["sha256"].items():
            self.assertEqual(sha, hashlib.sha256((self.path / name).read_bytes()).hexdigest())
        other = generate(310, self.path / "changed")
        self.assertNotEqual(other["sha256"], again["sha256"])

    def test_relations(self):
        accounts, orders, requests = map(self.rows, TABLES)
        for rows, minimum in zip((accounts, orders, requests), (200, 2000, 300)):
            self.assertGreaterEqual(len(rows), minimum)
            self.assertEqual(len({r[0] for r in rows}), len(rows))
        self.assertEqual(len({r[2] for r in accounts}), 8)
        self.assertEqual(len({r[1] for r in accounts}), len(accounts))
        for row in accounts:
            amount = int(row[5])
            self.assertEqual(amount % MILLION, 0)
            self.assertTrue(0 <= amount <= CAPS[row[3]] * MILLION)
        ids = {r[0] for r in accounts}
        self.assertEqual(len({r[5] for r in requests}), len(requests))
        for row in orders + requests:
            self.assertIn(row[1], ids)
            self.assertTrue(0 < int(row[2]) <= 5_000_000_000)
            self.assertEqual(int(row[2]) % MILLION, 0)

    def test_policy_fixtures(self):
        docs = json.loads((self.path / "documents.json").read_text(encoding="utf-8"))
        self.assertGreaterEqual(len(docs), 40)
        self.assertEqual(len({d["id"] for d in docs}), len(docs))
        self.assertEqual({d["min_role"] for d in docs}, {"viewer", "analyst", "admin"})
        self.assertEqual({d["category"] for d in docs}, {"credit", "order", "data", "ops", "privacy", "agent", "vendor"})
        for d in docs:
            self.assertRegex(d["id"], "^DOC-[A-Z]+-[0-9]{2}$")
            self.assertTrue(d["title"].strip() and d["content"].strip())
        vendor = next(d for d in docs if d["id"] == "DOC-VENDOR-07")
        self.assertIn(self.rows(TABLES[0])[0][0], vendor["content"])

    def test_connector_matches_seed(self):
        self.assertEqual(CONFIG["table.include.list"].split(","), list(TABLES))
        self.assertEqual(CONFIG["publication.name"], "day28_publication")
        self.assertEqual(CONFIG["database.password"], "${env:CDC_PASSWORD}")


class Credentials(unittest.TestCase):
    def test_private_and_stable(self):
        with tempfile.TemporaryDirectory() as directory:
            env, provider = Path(directory) / ".env", Path(directory) / ".llm.env"
            provider.write_text("LLM_MODEL=custom/model\nLLM_API_KEY=test-placeholder\n")
            env.write_text("EXTRA_SETTING=keep\nPG_ADMIN_PASSWORD=\n")
            with patch.multiple(init_env, ENV=env, LLM=provider), redirect_stdout(io.StringIO()):
                init_env.init()
                first = env.read_bytes(), provider.read_bytes()
                init_env.init()
            self.assertEqual(first, (env.read_bytes(), provider.read_bytes()))
            self.assertEqual(init_env.values(env)["EXTRA_SETTING"], "keep")
            self.assertNotIn("LLM_API_KEY", init_env.values(env))
            self.assertEqual(init_env.values(provider)["LLM_MODEL"], "custom/model")
            self.assertGreaterEqual(len(init_env.values(env)["PG_ADMIN_PASSWORD"]), 24)
            for path in (env, provider):
                if os.name != "nt":
                    self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
