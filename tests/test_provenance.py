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


if __name__ == "__main__":
    unittest.main()
