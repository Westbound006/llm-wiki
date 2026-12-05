import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts", "lib"))

import provenance_core as prov  # noqa: E402


class TestNormalizeUrl(unittest.TestCase):
    def test_lowercases_scheme_and_host(self):
        self.assertEqual(prov.normalize_url("HTTPS://Example.COM/Path"), "https://example.com/Path")

    def test_strips_default_https_port(self):
        self.assertEqual(prov.normalize_url("https://example.com:443/a"), "https://example.com/a")

    def test_strips_default_http_port(self):
        self.assertEqual(prov.normalize_url("http://example.com:80/a"), "http://example.com/a")

    def test_keeps_non_default_port(self):
        self.assertEqual(prov.normalize_url("https://example.com:8443/a"), "https://example.com:8443/a")

    def test_drops_trailing_slash_on_non_root_path(self):
        self.assertEqual(prov.normalize_url("https://example.com/a/b/"), "https://example.com/a/b")

    def test_root_path_stays_slash(self):
        self.assertEqual(prov.normalize_url("https://example.com"), "https://example.com/")
        self.assertEqual(prov.normalize_url("https://example.com/"), "https://example.com/")

    def test_drops_fragment(self):
        self.assertEqual(prov.normalize_url("https://example.com/a#section"), "https://example.com/a")

    def test_collapses_unreserved_percent_encoding(self):
        self.assertEqual(prov.normalize_url("https://example.com/%7Euser"), "https://example.com/~user")

    def test_preserves_reserved_percent_encoding(self):
        # %2F is a reserved character; decoding it would change path segment structure.
        self.assertEqual(prov.normalize_url("https://example.com/foo%2Fbar"), "https://example.com/foo%2Fbar")
        self.assertNotEqual(
            prov.normalize_url("https://example.com/foo%2Fbar"),
            prov.normalize_url("https://example.com/foo/bar"),
        )

    def test_non_url_passthrough(self):
        self.assertEqual(prov.normalize_url("raw/papers/2026-foo.md"), "raw/papers/2026-foo.md")
        self.assertEqual(prov.normalize_url("MANUAL"), "MANUAL")

    def test_equivalent_spellings_produce_same_identity(self):
        a = prov.normalize_url("HTTPS://Example.com:443/foo/bar/")
        b = prov.normalize_url("https://example.com/foo/bar")
        self.assertEqual(a, b)

    def test_out_of_range_port_does_not_raise(self):
        # urllib's .port accessor raises ValueError for a port outside
        # 0-65535; normalize_url must degrade gracefully instead of crashing
        # ingestion on a malformed, real-world URL.
        result = prov.normalize_url("http://example.com:99999/path")
        self.assertIn("example.com", result)
        self.assertIn("/path", result)

    def test_non_numeric_port_does_not_raise(self):
        result = prov.normalize_url("http://example.com:abc/path")
        self.assertIsInstance(result, str)


class TestLedger(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.root = Path(self.tmpdir.name)
        (self.root / "_index.md").write_text("# hub\n")

    def tearDown(self):
        self.tmpdir.cleanup()

    def test_add_source_is_new(self):
        result = prov.add_source(self.root, "https://example.com/a", "raw/articles/a.md")
        self.assertTrue(result["is_new"])
        self.assertIsNone(result["duplicate_of"])

    def test_add_source_detects_duplicate_by_normalized_identity(self):
        prov.add_source(self.root, "https://example.com/a", "raw/articles/a.md")
        result = prov.add_source(self.root, "https://Example.com:443/a", "raw/articles/a-again.md")
        self.assertFalse(result["is_new"])
        self.assertEqual(result["duplicate_of"], "raw/articles/a.md")

    def test_distinct_sources_not_flagged_as_duplicate(self):
        r1 = prov.add_source(self.root, "https://example.com/a", "raw/articles/a.md")
        r2 = prov.add_source(self.root, "https://example.com/b", "raw/articles/b.md")
        self.assertTrue(r1["is_new"])
        self.assertTrue(r2["is_new"])
        self.assertNotEqual(r1["id"], r2["id"])

    def test_list_sources_returns_registered_entries(self):
        prov.add_source(self.root, "https://example.com/a", "raw/articles/a.md")
        prov.add_source(self.root, "https://example.com/b", "raw/articles/b.md")
        sources = prov.list_sources(self.root)
        self.assertEqual(len(sources), 2)

    def test_independence_counts_distinct_identities(self):
        prov.add_source(self.root, "https://example.com/a", "raw/articles/a.md")
        prov.add_source(self.root, "https://example.com/b", "raw/articles/b.md")
        result = prov.independent_count(self.root, ["raw/articles/a.md", "raw/articles/b.md"])
        self.assertEqual(result["cited_count"], 2)
        self.assertEqual(result["independent_count"], 2)
        self.assertEqual(result["unregistered"], [])

    def test_independence_flags_unregistered_paths(self):
        prov.add_source(self.root, "https://example.com/a", "raw/articles/a.md")
        result = prov.independent_count(self.root, ["raw/articles/a.md", "raw/articles/never-registered.md"])
        self.assertEqual(result["cited_count"], 2)
        self.assertEqual(result["independent_count"], 2)
        self.assertEqual(result["unregistered"], ["raw/articles/never-registered.md"])

    def test_ledger_persists_across_loads(self):
        prov.add_source(self.root, "https://example.com/a", "raw/articles/a.md")
        # Simulate a fresh process by re-reading straight from disk.
        sources = prov.list_sources(self.root)
        self.assertEqual(len(sources), 1)
        self.assertEqual(sources[0]["raw_path"], "raw/articles/a.md")

    # --- duplicate linking & backfill -------------------------------------

    def _raw(self, rel, source):
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f'---\ntitle: "x"\nsource: {source}\ntype: articles\n---\nbody\n', encoding="utf-8")

    def test_default_add_leaves_ledger_unchanged_on_duplicate(self):
        prov.add_source(self.root, "https://example.com/a", "raw/articles/a.md")
        result = prov.add_source(self.root, "https://Example.com/a/", "raw/articles/b.md")
        self.assertFalse(result["is_new"])
        self.assertFalse(result["linked"])
        indep = prov.independent_count(self.root, ["raw/articles/a.md", "raw/articles/b.md"])
        self.assertEqual(indep["unregistered"], ["raw/articles/b.md"])

    def test_linked_duplicate_counts_as_one_identity(self):
        prov.add_source(self.root, "https://example.com/a", "raw/articles/a.md")
        result = prov.add_source(self.root, "https://example.com:443/a", "raw/articles/b.md", link_duplicate=True)
        self.assertTrue(result["linked"])
        indep = prov.independent_count(self.root, ["raw/articles/a.md", "raw/articles/b.md"])
        self.assertEqual(indep["cited_count"], 2)
        self.assertEqual(indep["independent_count"], 1)
        self.assertEqual(indep["unregistered"], [])

    def test_linking_is_idempotent(self):
        prov.add_source(self.root, "https://example.com/a", "raw/articles/a.md")
        prov.add_source(self.root, "https://example.com/a", "raw/articles/b.md", link_duplicate=True)
        prov.add_source(self.root, "https://example.com/a", "raw/articles/b.md", link_duplicate=True)
        entry = prov.list_sources(self.root)[0]
        self.assertEqual(entry["raw_paths"], ["raw/articles/a.md", "raw/articles/b.md"])

    def test_legacy_entry_without_raw_paths_still_resolves(self):
        prov.add_source(self.root, "https://example.com/a", "raw/articles/a.md")
        ledger = prov._load_ledger(self.root)
        for entry in ledger["sources"].values():
            entry.pop("raw_paths")
        prov._save_ledger(self.root, ledger)
        indep = prov.independent_count(self.root, ["raw/articles/a.md"])
        self.assertEqual(indep["unregistered"], [])

    def test_backfill_dry_run_writes_nothing(self):
        self._raw("raw/articles/a.md", "https://example.com/a")
        report = prov.backfill(self.root, dry_run=True)
        self.assertEqual(report["new_identities"], 1)
        self.assertEqual(prov.list_sources(self.root), [])

    def test_backfill_registers_links_and_skips(self):
        self._raw("raw/articles/a.md", '"https://example.com/a"')
        self._raw("raw/notes/b.md", "https://EXAMPLE.com/a/")
        self._raw("raw/notes/c.md", "MANUAL")
        self._raw("raw/notes/d.md", "Google Drive: folder")
        (self.root / "raw" / "_index.md").write_text("# Index\n", encoding="utf-8")
        dry = prov.backfill(self.root, dry_run=True)
        report = prov.backfill(self.root, dry_run=False)
        for key in ("scanned", "new_identities", "linked_duplicates", "skipped_non_url"):
            self.assertEqual(dry[key], report[key], key)
        self.assertEqual(report["scanned"], 4)
        self.assertEqual(report["new_identities"], 1)
        self.assertEqual(report["linked_duplicates"], 1)
        self.assertEqual(report["skipped_non_url"], 2)
        self.assertEqual(report["duplicate_groups"], [["raw/articles/a.md", "raw/notes/b.md"]])
        indep = prov.independent_count(self.root, ["raw/articles/a.md", "raw/notes/b.md"])
        self.assertEqual(indep["independent_count"], 1)
        again = prov.backfill(self.root, dry_run=False)
        self.assertEqual(again["already_registered"], 2)
        self.assertEqual(again["new_identities"] + again["linked_duplicates"], 0)

    def test_backfill_requires_raw_dir(self):
        with self.assertRaises(ValueError):
            prov.backfill(self.root, dry_run=True)

    def test_backfill_handles_messy_frontmatter(self):
        raw = self.root / "raw" / "notes"
        raw.mkdir(parents=True)
        (raw / "bom.md").write_text("\ufeff---\nsource: https://bom.com/x\n---\n", encoding="utf-8")
        (raw / "comment.md").write_text("---\nsource: https://c.com/x # note\n---\n", encoding="utf-8")
        (raw / "qcomment.md").write_text('---\nsource: "https://c.com/x" # note\n---\n', encoding="utf-8")
        (raw / "badipv6.md").write_text("---\nsource: http://[::1\n---\n", encoding="utf-8")
        (raw / "nohost.md").write_text("---\nsource: https://\n---\n", encoding="utf-8")
        (raw / "space.md").write_text("---\nsource: https://sp.com/a b\n---\n", encoding="utf-8")
        report = prov.backfill(self.root, dry_run=False)
        self.assertEqual(report["scanned"], 6)
        self.assertEqual(report["new_identities"], 2)      # bom.com, c.com
        self.assertEqual(report["linked_duplicates"], 1)   # comment + qcomment share c.com/x
        self.assertEqual(report["skipped_non_url"], 3)
        normalized = sorted(s["normalized"] for s in prov.list_sources(self.root))
        self.assertEqual(normalized, ["https://bom.com/x", "https://c.com/x"])

    def test_dry_run_creates_no_directory(self):
        (self.root / "raw").mkdir()
        prov.backfill(self.root, dry_run=True)
        prov.independent_count(self.root, ["raw/a.md"])
        self.assertFalse((self.root / ".wiki-provenance").exists())

    def test_independence_of_zero_sources_is_below_threshold(self):
        result = prov.independent_count(self.root, [])
        self.assertEqual(result["cited_count"], 0)
        self.assertEqual(result["independent_count"], 0)
        self.assertTrue(result["below_threshold"])
        self.assertEqual(result["unregistered"], [])
        self.assertFalse((self.root / ".wiki-provenance").exists())

    def test_below_threshold_flag(self):
        prov.add_source(self.root, "https://example.com/a", "raw/articles/a.md")
        prov.add_source(self.root, "https://example.com/b", "raw/articles/b.md")
        self.assertTrue(prov.independent_count(self.root, ["raw/articles/a.md"])["below_threshold"])
        self.assertFalse(prov.independent_count(self.root, ["raw/articles/a.md", "raw/articles/b.md"])["below_threshold"])

    def test_cli_independence_without_raw(self):
        import subprocess
        cli = Path(__file__).resolve().parent.parent / "scripts" / "llm-wiki-provenance"
        out = subprocess.run([sys.executable, str(cli), "independence", "--wiki", str(self.root)],
                             capture_output=True, text=True, check=True)
        data = __import__("json").loads(out.stdout)
        self.assertEqual(data["independent_count"], 0)
        self.assertTrue(data["below_threshold"])

    # --- generic homepages, routing fragments, rebuild ---------------------

    def test_routing_fragment_kept_plain_anchor_dropped(self):
        a = prov.normalize_url("https://mail.google.com/mail/u/0/#inbox/FMfcgA1")
        b = prov.normalize_url("https://mail.google.com/mail/u/0/#inbox/FMfcgB2")
        self.assertNotEqual(a, b)
        self.assertEqual(prov.normalize_url("https://example.com/page#section-2"),
                         prov.normalize_url("https://example.com/page"))
        self.assertTrue(prov.normalize_url("https://app.example.com/#/doc/1").endswith("#/doc/1"))

    def test_is_generic_url(self):
        for url in ("https://www.gedmatch.com/", "https://you.23andme.com", "HTTPS://DNAGenics.com:443/",
                    "https://app.example.com/#/", "https://app.example.com/#!"):
            self.assertTrue(prov.is_generic_url(prov.normalize_url(url)), url)
        for url in ("https://www.geneticlifehacks.com/mthfr/", "https://example.com/?id=3",
                    "https://mail.google.com/#inbox/abc"):
            self.assertFalse(prov.is_generic_url(prov.normalize_url(url)), url)

    def test_add_source_refuses_generic_url(self):
        result = prov.add_source(self.root, "https://www.gedmatch.com/", "raw/data/a.md")
        self.assertTrue(result["generic"])
        self.assertIsNone(result["duplicate_of"])
        again = prov.add_source(self.root, "https://www.gedmatch.com/", "raw/data/b.md", link_duplicate=True)
        self.assertTrue(again["generic"])
        self.assertEqual(prov.list_sources(self.root), [])

    def test_backfill_skips_homepages_and_keeps_gmail_messages_apart(self):
        for i in range(3):
            self._raw(f"raw/data/glh-{i}.md", "https://www.geneticlifehacks.com/")
        self._raw("raw/notes/mail-1.md", "https://mail.google.com/mail/u/0/#inbox/AAA")
        self._raw("raw/notes/mail-2.md", "https://mail.google.com/mail/u/0/#inbox/BBB")
        self._raw("raw/articles/x.md", "https://fmg.ac/Projects/page.htm")
        self._raw("raw/articles/x-copy.md", "https://fmg.ac/Projects/page.htm")
        report = prov.backfill(self.root, dry_run=False)
        self.assertEqual(report["skipped_generic"], 3)
        self.assertEqual(report["new_identities"], 3)
        self.assertEqual(report["linked_duplicates"], 1)
        self.assertEqual(report["duplicate_group_count"], 1)
        self.assertEqual(prov.independent_count(
            self.root, ["raw/data/glh-0.md", "raw/data/glh-1.md"])["independent_count"], 2)
        self.assertEqual(prov.independent_count(
            self.root, ["raw/notes/mail-1.md", "raw/notes/mail-2.md"])["independent_count"], 2)

    def test_rebuild_removes_links_made_by_older_rules(self):
        self._raw("raw/data/a.md", "https://dnagenics.com/")
        self._raw("raw/data/b.md", "https://dnagenics.com/")
        # Simulate a ledger written by the previous version: homepage linked.
        ledger = {"sources": {"old": {"id": "old", "url": "https://dnagenics.com/",
                                      "normalized": "https://dnagenics.com/", "raw_path": "raw/data/a.md",
                                      "raw_paths": ["raw/data/a.md", "raw/data/b.md"], "first_seen": "t"}}}
        prov._save_ledger(self.root, ledger)
        # Even before a rebuild, independence ignores the legacy generic entry.
        self.assertEqual(prov.independent_count(
            self.root, ["raw/data/a.md", "raw/data/b.md"])["independent_count"], 2)
        dry = prov.backfill(self.root, dry_run=True, rebuild=True)
        self.assertEqual(dry["previous_entries"], 1)
        self.assertEqual(len(prov.list_sources(self.root)), 1)  # dry run kept it
        report = prov.backfill(self.root, dry_run=False, rebuild=True)
        self.assertEqual(report["skipped_generic"], 2)
        self.assertEqual(prov.list_sources(self.root), [])

    def test_backfill_skips_raw_archive_folders(self):
        self._raw("raw/articles/a.md", "https://example.com/a")
        self._raw("raw/_duplicates/a-copy.md", "https://example.com/a")
        report = prov.backfill(self.root, dry_run=False)
        self.assertEqual(report["scanned"], 1)
        self.assertEqual(report["linked_duplicates"], 0)


if __name__ == "__main__":
    unittest.main()
