import hashlib
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts", "lib"))

import transaction_core as tx  # noqa: E402


def sha(content: str) -> str:
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


class TransactionTestBase(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.root = Path(self.tmpdir.name)
        (self.root / "_index.md").write_text("# hub\n")
        (self.root / "wiki" / "concepts").mkdir(parents=True)
        self.existing = self.root / "wiki" / "concepts" / "foo.md"
        self.existing.write_text("old content\n")

    def tearDown(self):
        self.tmpdir.cleanup()

    def bundle(self, changes, operation_type="test"):
        return {"schema": tx.SCHEMA, "operation_type": operation_type, "changes": changes}


class TestInspect(TransactionTestBase):
    def test_valid_edit_and_create(self):
        bundle = self.bundle(
            [
                {"path": "wiki/concepts/foo.md", "mode": "edit", "expected_sha256": sha("old content\n"), "content": "new\n"},
                {"path": "wiki/concepts/bar.md", "mode": "create", "content": "brand new\n"},
            ]
        )
        report = tx.inspect(bundle, self.root)
        self.assertTrue(report["ok"])
        self.assertEqual(len(report["changes"]), 2)

    def test_hash_mismatch_detected(self):
        bundle = self.bundle(
            [{"path": "wiki/concepts/foo.md", "mode": "edit", "expected_sha256": sha("wrong\n"), "content": "new\n"}]
        )
        report = tx.inspect(bundle, self.root)
        self.assertFalse(report["ok"])
        self.assertEqual(report["changes"][0]["code"], "CONTENT_HASH_MISMATCH")

    def test_create_on_existing_file_rejected(self):
        bundle = self.bundle([{"path": "wiki/concepts/foo.md", "mode": "create", "content": "x"}])
        report = tx.inspect(bundle, self.root)
        self.assertFalse(report["ok"])
        self.assertEqual(report["changes"][0]["code"], "ALREADY_EXISTS")

    def test_edit_on_missing_file_rejected(self):
        bundle = self.bundle(
            [{"path": "wiki/concepts/missing.md", "mode": "edit", "expected_sha256": sha("x"), "content": "y"}]
        )
        report = tx.inspect(bundle, self.root)
        self.assertFalse(report["ok"])
        self.assertEqual(report["changes"][0]["code"], "MISSING_TARGET")

    def test_traversal_path_rejected(self):
        bundle = self.bundle([{"path": "../outside.md", "mode": "create", "content": "x"}])
        report = tx.inspect(bundle, self.root)
        self.assertFalse(report["ok"])
        self.assertEqual(report["changes"][0]["code"], "PATH_TRAVERSAL")

    def test_deterministic_plan_hash(self):
        bundle = self.bundle([{"path": "wiki/concepts/bar.md", "mode": "create", "content": "x"}])
        r1 = tx.inspect(bundle, self.root)
        r2 = tx.inspect(bundle, self.root)
        self.assertEqual(r1["approval_sha256"], r2["approval_sha256"])


class TestLoadBundle(TransactionTestBase):
    def test_rejects_bad_schema(self):
        path = self.root / "bad.json"
        path.write_text(json.dumps({"schema": "nope", "changes": []}))
        with self.assertRaises(tx.TransactionError) as ctx:
            tx.load_bundle(path)
        self.assertEqual(ctx.exception.code, "BAD_SCHEMA")

    def test_rejects_empty_changes(self):
        path = self.root / "empty.json"
        path.write_text(json.dumps({"schema": tx.SCHEMA, "changes": []}))
        with self.assertRaises(tx.TransactionError) as ctx:
            tx.load_bundle(path)
        self.assertEqual(ctx.exception.code, "EMPTY_PLAN")

    def test_rejects_duplicate_path_in_one_bundle(self):
        path = self.root / "dup.json"
        path.write_text(
            json.dumps(
                {
                    "schema": tx.SCHEMA,
                    "changes": [
                        {"path": "a.md", "mode": "create", "content": "1"},
                        {"path": "a.md", "mode": "create", "content": "2"},
                    ],
                }
            )
        )
        with self.assertRaises(tx.TransactionError) as ctx:
            tx.load_bundle(path)
        self.assertEqual(ctx.exception.code, "DUPLICATE_PATH")

    def test_rejects_edit_without_precondition(self):
        path = self.root / "noprecond.json"
        path.write_text(
            json.dumps({"schema": tx.SCHEMA, "changes": [{"path": "a.md", "mode": "edit", "content": "x"}]})
        )
        with self.assertRaises(tx.TransactionError) as ctx:
            tx.load_bundle(path)
        self.assertEqual(ctx.exception.code, "MISSING_PRECONDITION")


class TestApply(TransactionTestBase):
    def test_apply_writes_content_and_journal(self):
        bundle = self.bundle(
            [{"path": "wiki/concepts/foo.md", "mode": "edit", "expected_sha256": sha("old content\n"), "content": "updated\n"}]
        )
        report = tx.inspect(bundle, self.root)
        result = tx.apply(bundle, self.root, report["approval_sha256"])
        self.assertEqual(result["status"], "applied")
        self.assertEqual(self.existing.read_text(), "updated\n")

        journal_path = self.root / ".wiki-transactions" / f"{result['op_id']}.json"
        self.assertTrue(journal_path.exists())
        journal = json.loads(journal_path.read_text())
        self.assertEqual(journal["status"], "applied")

    def test_apply_rejects_mismatched_approval_hash(self):
        bundle = self.bundle(
            [{"path": "wiki/concepts/foo.md", "mode": "edit", "expected_sha256": sha("old content\n"), "content": "x\n"}]
        )
        with self.assertRaises(tx.TransactionError) as ctx:
            tx.apply(bundle, self.root, "not-the-real-hash")
        self.assertEqual(ctx.exception.code, "APPROVAL_MISMATCH")

    def test_apply_is_idempotent_on_identical_bundle(self):
        bundle = self.bundle([{"path": "wiki/concepts/bar.md", "mode": "create", "content": "x\n"}])
        report = tx.inspect(bundle, self.root)
        r1 = tx.apply(bundle, self.root, report["approval_sha256"])
        r2 = tx.apply(bundle, self.root, report["approval_sha256"])
        self.assertEqual(r1["status"], "applied")
        self.assertEqual(r2["status"], "no-op")

    def test_apply_refuses_stale_precondition_race(self):
        bundle = self.bundle(
            [{"path": "wiki/concepts/foo.md", "mode": "edit", "expected_sha256": sha("old content\n"), "content": "x\n"}]
        )
        report = tx.inspect(bundle, self.root)
        # Simulate a concurrent write between inspect and apply.
        self.existing.write_text("someone else changed this\n")
        with self.assertRaises(tx.TransactionError) as ctx:
            tx.apply(bundle, self.root, report["approval_sha256"])
        self.assertEqual(ctx.exception.code, "PRECONDITION_FAILED")

    def test_apply_batch_is_all_or_nothing(self):
        bundle = self.bundle(
            [
                {"path": "wiki/concepts/foo.md", "mode": "edit", "expected_sha256": sha("old content\n"), "content": "x\n"},
                {"path": "wiki/concepts/missing.md", "mode": "edit", "expected_sha256": sha("y"), "content": "z"},
            ]
        )
        with self.assertRaises(tx.TransactionError):
            tx.apply(bundle, self.root, tx._plan_hash(bundle))
        # foo.md must be untouched since the batch as a whole failed precondition check.
        self.assertEqual(self.existing.read_text(), "old content\n")

    def test_delete_removes_file(self):
        bundle = self.bundle(
            [{"path": "wiki/concepts/foo.md", "mode": "delete", "expected_sha256": sha("old content\n")}]
        )
        report = tx.inspect(bundle, self.root)
        tx.apply(bundle, self.root, report["approval_sha256"])
        self.assertFalse(self.existing.exists())

    def test_apply_resumes_interrupted_pending_journal(self):
        # Simulate an apply that wrote the journal and finished the write,
        # but crashed before marking the journal "applied".
        bundle = self.bundle(
            [{"path": "wiki/concepts/foo.md", "mode": "edit", "expected_sha256": sha("old content\n"), "content": "resumed\n"}]
        )
        plan_hash = tx._plan_hash(bundle)
        op_id = plan_hash[:16]
        journal_dir = self.root / ".wiki-transactions"
        journal_dir.mkdir()
        journal = {
            "op_id": op_id,
            "operation_type": "test",
            "approval_sha256": plan_hash,
            "changes": bundle["changes"],
            "status": "pending",
        }
        (journal_dir / f"{op_id}.json").write_text(json.dumps(journal))
        self.existing.write_text("resumed\n")  # the write itself already landed

        result = tx.apply(bundle, self.root, plan_hash)
        self.assertEqual(result["status"], "applied")
        journal_after = json.loads((journal_dir / f"{op_id}.json").read_text())
        self.assertEqual(journal_after["status"], "applied")


class TestRecover(TransactionTestBase):
    def test_recover_completes_pending_journal(self):
        bundle = self.bundle([{"path": "wiki/concepts/bar.md", "mode": "create", "content": "recovered\n"}])
        plan_hash = tx._plan_hash(bundle)
        op_id = plan_hash[:16]
        journal_dir = self.root / ".wiki-transactions"
        journal_dir.mkdir()
        journal = {
            "op_id": op_id,
            "operation_type": "test",
            "approval_sha256": plan_hash,
            "changes": bundle["changes"],
            "status": "pending",
        }
        (journal_dir / f"{op_id}.json").write_text(json.dumps(journal))

        result = tx.recover(self.root)
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["status"], "recovered")
        self.assertEqual((self.root / "wiki" / "concepts" / "bar.md").read_text(), "recovered\n")

        journal_after = json.loads((journal_dir / f"{op_id}.json").read_text())
        self.assertEqual(journal_after["status"], "applied")

    def test_recover_is_noop_with_no_pending_journals(self):
        self.assertEqual(tx.recover(self.root), [])

    def test_recover_refuses_to_clobber_concurrent_modification(self):
        # A transaction was pending against foo.md's original content, but
        # before recovery runs, some other process wrote a THIRD version
        # that is neither the pre-state nor the post-state.
        bundle = self.bundle(
            [{"path": "wiki/concepts/foo.md", "mode": "edit", "expected_sha256": sha("old content\n"), "content": "journal's new content\n"}]
        )
        plan_hash = tx._plan_hash(bundle)
        op_id = plan_hash[:16]
        journal_dir = self.root / ".wiki-transactions"
        journal_dir.mkdir()
        journal = {
            "op_id": op_id,
            "operation_type": "test",
            "approval_sha256": plan_hash,
            "changes": bundle["changes"],
            "status": "pending",
        }
        (journal_dir / f"{op_id}.json").write_text(json.dumps(journal))

        self.existing.write_text("someone else's concurrent edit\n")

        result = tx.recover(self.root)
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["status"], "conflict")
        # The concurrent edit must survive untouched.
        self.assertEqual(self.existing.read_text(), "someone else's concurrent edit\n")
        # And the journal must stay pending, not be marked applied.
        journal_after = json.loads((journal_dir / f"{op_id}.json").read_text())
        self.assertEqual(journal_after["status"], "pending")


if __name__ == "__main__":
    unittest.main()
