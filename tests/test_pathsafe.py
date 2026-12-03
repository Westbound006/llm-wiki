import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts", "lib"))

import pathsafe  # noqa: E402


class TestValidateRelativePath(unittest.TestCase):
    def test_accepts_normal_path(self):
        pathsafe.validate_relative_path("raw/articles/2026-04-04-foo.md")

    def test_rejects_empty(self):
        with self.assertRaises(pathsafe.PathSafetyError) as ctx:
            pathsafe.validate_relative_path("")
        self.assertEqual(ctx.exception.code, "EMPTY_PATH")

    def test_rejects_absolute_unix(self):
        with self.assertRaises(pathsafe.PathSafetyError) as ctx:
            pathsafe.validate_relative_path("/etc/passwd")
        self.assertEqual(ctx.exception.code, "ABSOLUTE_PATH")

    def test_rejects_absolute_windows(self):
        with self.assertRaises(pathsafe.PathSafetyError) as ctx:
            pathsafe.validate_relative_path("C:/Windows/system32")
        self.assertEqual(ctx.exception.code, "ABSOLUTE_PATH")

    def test_rejects_traversal(self):
        with self.assertRaises(pathsafe.PathSafetyError) as ctx:
            pathsafe.validate_relative_path("../../etc/passwd")
        self.assertEqual(ctx.exception.code, "PATH_TRAVERSAL")

    def test_rejects_traversal_mid_path(self):
        with self.assertRaises(pathsafe.PathSafetyError) as ctx:
            pathsafe.validate_relative_path("wiki/../../../etc/passwd")
        self.assertEqual(ctx.exception.code, "PATH_TRAVERSAL")

    def test_rejects_windows_reserved_name(self):
        for name in ["CON.md", "con.md", "NUL", "COM1.md", "LPT9.md"]:
            with self.assertRaises(pathsafe.PathSafetyError) as ctx:
                pathsafe.validate_relative_path(f"raw/{name}")
            self.assertEqual(ctx.exception.code, "UNPORTABLE_WRITE_PATH")

    def test_rejects_illegal_chars(self):
        for bad in ['raw/foo:bar.md', 'raw/foo<bar.md', 'raw/foo"bar.md', "raw/foo|bar.md"]:
            with self.assertRaises(pathsafe.PathSafetyError) as ctx:
                pathsafe.validate_relative_path(bad)
            self.assertEqual(ctx.exception.code, "UNPORTABLE_WRITE_PATH")

    def test_rejects_trailing_dot_or_space(self):
        with self.assertRaises(pathsafe.PathSafetyError):
            pathsafe.validate_relative_path("raw/foo.")
        with self.assertRaises(pathsafe.PathSafetyError):
            pathsafe.validate_relative_path("raw/foo ")

    def test_allows_legit_dotted_filenames(self):
        pathsafe.validate_relative_path("wiki/concepts/foo.bar.md")


class TestResolveConfined(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.root = Path(self.tmpdir.name)
        (self.root / "wiki").mkdir()

    def tearDown(self):
        self.tmpdir.cleanup()

    def test_resolves_inside_root(self):
        target = pathsafe.resolve_confined(self.root, "wiki/concepts/foo.md")
        self.assertTrue(str(target).startswith(str(self.root)))

    def test_rejects_traversal_escape(self):
        with self.assertRaises(pathsafe.PathSafetyError):
            pathsafe.resolve_confined(self.root, "../outside.md")

    def test_rejects_symlink_escape(self):
        outside = Path(tempfile.mkdtemp())
        try:
            (self.root / "escape").symlink_to(outside, target_is_directory=True)
            with self.assertRaises(pathsafe.PathSafetyError) as ctx:
                pathsafe.resolve_confined(self.root, "escape/evil.md")
            self.assertEqual(ctx.exception.code, "PATH_ESCAPE")
        finally:
            import shutil

            shutil.rmtree(outside, ignore_errors=True)

    def test_rejects_writing_through_existing_symlink_file(self):
        real = self.root / "real.md"
        real.write_text("x")
        link = self.root / "link.md"
        link.symlink_to(real)
        with self.assertRaises(pathsafe.PathSafetyError) as ctx:
            pathsafe.resolve_confined(self.root, "link.md")
        self.assertEqual(ctx.exception.code, "SYMLINK_TARGET")

    def test_rejects_writing_through_dangling_symlink(self):
        # A symlink whose target does not exist: .exists() is False for it,
        # but .is_symlink() is still True. The guard must key off the latter.
        link = self.root / "dangling.md"
        link.symlink_to(self.root / "does-not-exist.md")
        self.assertFalse(link.exists())
        self.assertTrue(link.is_symlink())
        with self.assertRaises(pathsafe.PathSafetyError) as ctx:
            pathsafe.resolve_confined(self.root, "dangling.md")
        self.assertEqual(ctx.exception.code, "SYMLINK_TARGET")


class TestHashingAndAtomicWrite(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.root = Path(self.tmpdir.name)

    def tearDown(self):
        self.tmpdir.cleanup()

    def test_hash_is_byte_exact_not_crlf_normalized(self):
        p1 = self.root / "lf.md"
        p2 = self.root / "crlf.md"
        p1.write_bytes(b"line one\nline two\n")
        p2.write_bytes(b"line one\r\nline two\r\n")
        self.assertNotEqual(pathsafe.sha256_file(p1), pathsafe.sha256_file(p2))

    def test_atomic_write_creates_file_with_exact_content(self):
        target = self.root / "out.md"
        pathsafe.atomic_write(target, "hello world\n")
        self.assertEqual(target.read_text(), "hello world\n")

    def test_atomic_write_leaves_no_temp_file_behind(self):
        target = self.root / "out.md"
        pathsafe.atomic_write(target, "content")
        remaining = list(self.root.iterdir())
        self.assertEqual(remaining, [target])

    def test_atomic_delete_rejects_dangling_symlink_instead_of_silent_noop(self):
        link = self.root / "dangling.md"
        link.symlink_to(self.root / "does-not-exist.md")
        with self.assertRaises(pathsafe.PathSafetyError) as ctx:
            pathsafe.atomic_delete(link)
        self.assertEqual(ctx.exception.code, "SYMLINK_TARGET")
        # The symlink entry itself must still be there -- rejected, not silently no-op'd.
        self.assertTrue(link.is_symlink())

    def test_atomic_delete_is_noop_on_genuinely_missing_path(self):
        missing = self.root / "never-existed.md"
        pathsafe.atomic_delete(missing)  # must not raise


if __name__ == "__main__":
    unittest.main()
