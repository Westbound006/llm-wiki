import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts", "lib"))

import bm25_core as bm25  # noqa: E402


class TestTokenize(unittest.TestCase):
    def test_ascii_lowercased_words(self):
        self.assertEqual(bm25.tokenize("Self-Attention Model"), ["self", "attention", "model"])

    def test_cjk_becomes_bigrams(self):
        tokens = bm25.tokenize("自然言語処理")
        # 6 CJK chars -> 5 overlapping bigrams
        self.assertEqual(len(tokens), 5)
        self.assertIn("自然", tokens)
        self.assertIn("然言", tokens)

    def test_mixed_ascii_and_cjk(self):
        tokens = bm25.tokenize("BERT is 自然言語処理 model")
        self.assertIn("bert", tokens)
        self.assertIn("model", tokens)
        self.assertIn("自然", tokens)

    def test_empty_string(self):
        self.assertEqual(bm25.tokenize(""), [])


class TestBuildAndQuery(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.root = Path(self.tmpdir.name)
        (self.root / "_index.md").write_text("# hub\n")
        concepts = self.root / "wiki" / "concepts"
        concepts.mkdir(parents=True)
        (concepts / "transformer.md").write_text(
            "---\ntitle: Transformer\n---\n"
            "The transformer architecture relies on self-attention to model "
            "relationships between tokens without recurrence.\n"
        )
        topics = self.root / "wiki" / "topics"
        topics.mkdir(parents=True)
        (topics / "deep-learning.md").write_text(
            "---\ntitle: Deep Learning\n---\n"
            "Deep learning uses layered neural networks and gradient descent "
            "to optimize weights.\n"
        )
        (self.root / "wiki" / "_index.md").write_text("# wiki index\n")  # must be excluded

    def tearDown(self):
        self.tmpdir.cleanup()

    def test_build_excludes_index_files(self):
        index = bm25.build_index(self.root)
        paths = {d["path"] for d in index["docs"]}
        self.assertTrue(all(not p.endswith("_index.md") for p in paths))

    def test_build_finds_both_articles(self):
        index = bm25.build_index(self.root)
        paths = {d["path"] for d in index["docs"]}
        self.assertIn("wiki/concepts/transformer.md", paths)
        self.assertIn("wiki/topics/deep-learning.md", paths)

    def test_query_ranks_relevant_article_first(self):
        index = bm25.build_index(self.root)
        result = bm25.query(index, "self-attention transformer tokens", top_k=5)
        self.assertGreater(len(result["results"]), 0)
        self.assertEqual(result["results"][0]["path"], "wiki/concepts/transformer.md")

    def test_query_dedupes_by_page(self):
        index = bm25.build_index(self.root)
        result = bm25.query(index, "transformer attention model tokens", top_k=5)
        paths = [r["path"] for r in result["results"]]
        self.assertEqual(len(paths), len(set(paths)))

    def test_query_rejects_oversized_input(self):
        index = bm25.build_index(self.root)
        with self.assertRaises(ValueError):
            bm25.query(index, "x" * 5000, top_k=5)

    def test_query_rejects_bad_top_k(self):
        index = bm25.build_index(self.root)
        with self.assertRaises(ValueError):
            bm25.query(index, "transformer", top_k=0)
        with self.assertRaises(ValueError):
            bm25.query(index, "transformer", top_k=101)

    def test_save_and_load_roundtrip(self):
        index = bm25.build_index(self.root)
        bm25.save_index(self.root, index)
        loaded = bm25.load_index(self.root)
        self.assertEqual(loaded["n_docs"], index["n_docs"])

    def test_load_missing_index_raises(self):
        with self.assertRaises(FileNotFoundError):
            bm25.load_index(self.root)

    def test_check_stale_detects_modified_file(self):
        index = bm25.build_index(self.root)
        bm25.save_index(self.root, index)
        time.sleep(1.1)  # ensure mtime resolution difference
        (self.root / "wiki" / "concepts" / "transformer.md").write_text(
            "---\ntitle: Transformer\n---\nupdated content entirely.\n"
        )
        stale = bm25.check_stale(self.root, index)
        self.assertIn("wiki/concepts/transformer.md", stale)

    def test_check_stale_detects_deleted_file(self):
        index = bm25.build_index(self.root)
        (self.root / "wiki" / "topics" / "deep-learning.md").unlink()
        stale = bm25.check_stale(self.root, index)
        self.assertIn("wiki/topics/deep-learning.md", stale)

    def test_check_stale_clean_index_reports_nothing(self):
        index = bm25.build_index(self.root)
        stale = bm25.check_stale(self.root, index)
        self.assertEqual(stale, [])


if __name__ == "__main__":
    unittest.main()
