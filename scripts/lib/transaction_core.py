"""Recoverable operation transactions for llm-wiki.

A transaction bundle describes a batch of file changes (create/edit/delete)
against one wiki. The lifecycle is always:

    inspect   -> validates the bundle against current disk state, returns a
                 deterministic approval_sha256 for the plan. Never writes.
    apply     -> re-verifies the approval hash and every precondition, writes
                 a journal entry BEFORE touching any file, then applies all
                 changes atomically. If interrupted mid-apply, the journal
                 entry stays "pending".
    recover   -> scans for "pending" journal entries and replays/completes
                 them idempotently.

This exists so operations that can rewrite or delete existing wiki content
(lint --fix, Structural Guardian auto-fixes, future retract/fix-style
commands) go through one reviewed, hash-verified path instead of ad hoc
Write/Edit/Bash calls.
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any

from pathsafe import (
    PathSafetyError,
    atomic_delete,
    atomic_write,
    resolve_confined,
    sha256_bytes,
    sha256_file,
)

SCHEMA = "llm-wiki.transaction.v1"
VALID_MODES = {"create", "edit", "delete"}


class TransactionError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def _canonical_json(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def _plan_hash(bundle: dict) -> str:
    import hashlib

    plan_view = {
        "schema": bundle.get("schema"),
        "operation_type": bundle.get("operation_type"),
        "changes": bundle.get("changes", []),
    }
    return hashlib.sha256(_canonical_json(plan_view).encode("utf-8")).hexdigest()


def load_bundle(bundle_path: Path) -> dict:
    with open(bundle_path, "r", encoding="utf-8") as f:
        bundle = json.load(f)
    if bundle.get("schema") != SCHEMA:
        raise TransactionError("BAD_SCHEMA", f"expected schema {SCHEMA!r}, got {bundle.get('schema')!r}")
    changes = bundle.get("changes")
    if not isinstance(changes, list) or not changes:
        raise TransactionError("EMPTY_PLAN", "bundle has no changes")
    seen_paths = set()
    for change in changes:
        mode = change.get("mode")
        path = change.get("path")
        if mode not in VALID_MODES:
            raise TransactionError("BAD_MODE", f"invalid mode: {mode!r}")
        if not isinstance(path, str) or not path:
            raise TransactionError("BAD_PATH", f"invalid path: {path!r}")
        if path in seen_paths:
            raise TransactionError("DUPLICATE_PATH", f"path appears twice in one bundle: {path}")
        seen_paths.add(path)
        if mode in ("edit", "delete") and not change.get("expected_sha256"):
            raise TransactionError(
                "MISSING_PRECONDITION", f"{mode} of {path} needs expected_sha256"
            )
        if mode in ("create", "edit") and "content" not in change:
            raise TransactionError("MISSING_CONTENT", f"{mode} of {path} needs content")
    return bundle


def _journal_dir(wiki_root: Path) -> Path:
    d = wiki_root / ".wiki-transactions"
    d.mkdir(parents=True, exist_ok=True)
    return d


def inspect(bundle: dict, wiki_root: Path) -> dict:
    """Validate a bundle against current disk state. Never writes. Returns a
    report including the deterministic approval_sha256 for the plan."""
    if not (wiki_root / "_index.md").exists() and not (wiki_root / "wikis.json").exists():
        raise TransactionError("NO_WIKI", f"{wiki_root} does not look like a wiki root")

    results = []
    for change in bundle["changes"]:
        mode, rel_path = change["mode"], change["path"]
        entry = {"path": rel_path, "mode": mode}
        try:
            target = resolve_confined(wiki_root, rel_path)
        except PathSafetyError as e:
            entry.update(status="error", code=e.code, message=str(e))
            results.append(entry)
            continue

        exists = target.exists()
        if mode == "create":
            if exists:
                entry.update(status="error", code="ALREADY_EXISTS", message=f"{rel_path} already exists")
            else:
                entry.update(status="ok")
        else:  # edit or delete
            if not exists:
                entry.update(status="error", code="MISSING_TARGET", message=f"{rel_path} does not exist")
            else:
                current_hash = sha256_file(target)
                if current_hash != change["expected_sha256"]:
                    entry.update(
                        status="error",
                        code="CONTENT_HASH_MISMATCH",
                        message=f"{rel_path} changed since the plan was built",
                        current_sha256=current_hash,
                    )
                else:
                    entry.update(status="ok")
        results.append(entry)

    plan_hash = _plan_hash(bundle)
    op_id = plan_hash[:16]
    ok = all(r["status"] == "ok" for r in results)
    return {
        "ok": ok,
        "op_id": op_id,
        "approval_sha256": plan_hash,
        "operation_type": bundle.get("operation_type"),
        "reason": bundle.get("reason"),
        "changes": results,
    }


def apply(bundle: dict, wiki_root: Path, approved_plan_sha256: str) -> dict:
    plan_hash = _plan_hash(bundle)
    if approved_plan_sha256 != plan_hash:
        raise TransactionError(
            "APPROVAL_MISMATCH",
            f"--approved-plan-sha256 does not match recomputed plan hash "
            f"({approved_plan_sha256} != {plan_hash}); re-inspect and re-approve",
        )
    op_id = plan_hash[:16]

    journal_path = _journal_dir(wiki_root) / f"{op_id}.json"
    if journal_path.exists():
        existing = json.loads(journal_path.read_text(encoding="utf-8"))
        if existing.get("status") == "applied":
            return {"ok": True, "op_id": op_id, "status": "no-op", "changed_paths": existing.get("changed_paths", [])}
        # status == "pending": a previous apply wrote the journal but was
        # interrupted before finishing. Re-running the fresh-apply path below
        # would spuriously fail (inspect() sees changes that already landed
        # as ALREADY_EXISTS/hash-mismatches), so resume via the same
        # precondition-checked replay recover() uses instead.
        result = _replay_pending(existing, wiki_root)
        if result["status"] == "conflict":
            raise TransactionError(
                "PRECONDITION_FAILED",
                f"cannot resume interrupted transaction {op_id}: " + json.dumps(result["conflicts"]),
            )
        existing["status"] = "applied"
        existing["changed_paths"] = result["changed_paths"]
        existing["finished"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        journal_path.write_text(_canonical_json(existing), encoding="utf-8")
        return {"ok": True, "op_id": op_id, "status": "applied", "changed_paths": result["changed_paths"]}

    # Re-verify every precondition immediately before writing (race protection).
    report = inspect(bundle, wiki_root)
    if not report["ok"]:
        raise TransactionError("PRECONDITION_FAILED", json.dumps(report["changes"]))

    journal = {
        "op_id": op_id,
        "operation_type": bundle.get("operation_type"),
        "reason": bundle.get("reason"),
        "approval_sha256": plan_hash,
        "changes": bundle["changes"],
        "status": "pending",
        "started": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    journal_path.write_text(_canonical_json(journal), encoding="utf-8")

    changed_paths = _apply_changes(bundle["changes"], wiki_root)

    journal["status"] = "applied"
    journal["changed_paths"] = changed_paths
    journal["finished"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    journal_path.write_text(_canonical_json(journal), encoding="utf-8")

    return {"ok": True, "op_id": op_id, "status": "applied", "changed_paths": changed_paths}


def _apply_changes(changes: list, wiki_root: Path) -> list:
    changed_paths = []
    for change in changes:
        mode, rel_path = change["mode"], change["path"]
        target = resolve_confined(wiki_root, rel_path)
        if mode in ("create", "edit"):
            atomic_write(target, change["content"])
        elif mode == "delete":
            atomic_delete(target)
        changed_paths.append(rel_path)
    return changed_paths


def _replay_pending(journal: dict, wiki_root: Path) -> dict:
    """Idempotently finish a 'pending' journal's changes. Re-checks each
    change's original precondition (expected_sha256, or the post-write
    content hash for changes already completed before an interruption)
    against current disk state before writing anything -- this is what
    keeps replay from silently clobbering a file some other process touched
    between the interruption and recovery. All-or-nothing: if any change
    conflicts, nothing is written and the journal stays 'pending' for
    manual review.

    Returns {"status": "applied", "changed_paths": [...]} or
    {"status": "conflict", "conflicts": [...]}.
    """
    plan = []  # (rel_path, action, target, content) where action in {"skip","write","delete"}
    conflicts = []

    for change in journal["changes"]:
        mode, rel_path = change["mode"], change["path"]
        target = resolve_confined(wiki_root, rel_path)

        if mode in ("create", "edit"):
            content = change["content"]
            new_hash = sha256_bytes(content.encode("utf-8"))
            if target.exists() and sha256_file(target) == new_hash:
                plan.append((rel_path, "skip", target, None))
                continue
            if mode == "create" and target.exists():
                conflicts.append({"path": rel_path, "code": "ALREADY_EXISTS"})
                continue
            if mode == "edit":
                if not target.exists():
                    conflicts.append({"path": rel_path, "code": "MISSING_TARGET"})
                    continue
                current_hash = sha256_file(target)
                if current_hash != change.get("expected_sha256"):
                    conflicts.append(
                        {"path": rel_path, "code": "CONTENT_HASH_MISMATCH", "current_sha256": current_hash}
                    )
                    continue
            plan.append((rel_path, "write", target, content))
        elif mode == "delete":
            if not target.exists():
                plan.append((rel_path, "skip", target, None))
                continue
            current_hash = sha256_file(target)
            if current_hash != change.get("expected_sha256"):
                conflicts.append(
                    {"path": rel_path, "code": "CONTENT_HASH_MISMATCH", "current_sha256": current_hash}
                )
                continue
            plan.append((rel_path, "delete", target, None))

    if conflicts:
        return {"status": "conflict", "conflicts": conflicts}

    changed_paths = []
    for rel_path, action, target, content in plan:
        if action == "write":
            atomic_write(target, content)
        elif action == "delete":
            atomic_delete(target)
        changed_paths.append(rel_path)

    return {"status": "applied", "changed_paths": changed_paths}


def recover(wiki_root: Path) -> list:
    """Find pending journal entries and finish them idempotently."""
    recovered = []
    journal_dir = wiki_root / ".wiki-transactions"
    if not journal_dir.exists():
        return recovered

    for journal_path in sorted(journal_dir.glob("*.json")):
        journal = json.loads(journal_path.read_text(encoding="utf-8"))
        if journal.get("status") != "pending":
            continue

        bundle = {
            "schema": SCHEMA,
            "operation_type": journal.get("operation_type"),
            "changes": journal["changes"],
        }
        plan_hash = _plan_hash(bundle)
        if plan_hash != journal.get("approval_sha256"):
            # Journal was tampered with or corrupted; leave it for manual review.
            recovered.append({"op_id": journal["op_id"], "status": "corrupt", "path": str(journal_path)})
            continue

        result = _replay_pending(journal, wiki_root)
        if result["status"] == "conflict":
            # Leave the journal pending -- do not mark it applied or write
            # anything when a concurrent change conflicts with the plan.
            recovered.append(
                {"op_id": journal["op_id"], "status": "conflict", "conflicts": result["conflicts"]}
            )
            continue

        journal["status"] = "applied"
        journal["changed_paths"] = result["changed_paths"]
        journal["finished"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        journal_path.write_text(_canonical_json(journal), encoding="utf-8")
        recovered.append(
            {"op_id": journal["op_id"], "status": "recovered", "changed_paths": result["changed_paths"]}
        )

    return recovered
