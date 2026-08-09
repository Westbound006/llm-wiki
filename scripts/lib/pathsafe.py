"""Portable path validation and byte-exact hashing for llm-wiki mutations.

Every script that writes inside a wiki should route the target path through
`resolve_confined()` before touching disk. This rejects the same class of bug
on any platform (traversal, symlink escape, Windows-reserved device names,
characters illegal on NTFS/FAT) so a plan approved on one machine means the
same thing on another.
"""

from __future__ import annotations

import hashlib
import os
import re
import stat
from pathlib import Path


class PathSafetyError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


_WINDOWS_RESERVED = {
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}

_ILLEGAL_CHARS = re.compile(r'[<>:"|?*\x00-\x1f]')


def validate_relative_path(rel_path: str) -> None:
    """Raise PathSafetyError if rel_path is unsafe to write on any supported OS."""
    if not rel_path:
        raise PathSafetyError("EMPTY_PATH", "path is empty")

    normalized = rel_path.replace("\\", "/")

    if normalized.startswith("/") or re.match(r"^[A-Za-z]:", normalized):
        raise PathSafetyError("ABSOLUTE_PATH", f"path must be wiki-relative: {rel_path!r}")

    parts = [p for p in normalized.split("/") if p != ""]
    if not parts:
        raise PathSafetyError("EMPTY_PATH", "path is empty")

    for part in parts:
        if part == "..":
            raise PathSafetyError("PATH_TRAVERSAL", f"'..' segment not allowed: {rel_path!r}")
        if part == ".":
            continue
        if _ILLEGAL_CHARS.search(part):
            raise PathSafetyError("UNPORTABLE_WRITE_PATH", f"illegal character in {part!r}")
        if part != part.rstrip(" ."):
            raise PathSafetyError(
                "UNPORTABLE_WRITE_PATH", f"trailing dot/space not portable: {part!r}"
            )
        stem = part.split(".")[0].upper()
        if stem in _WINDOWS_RESERVED:
            raise PathSafetyError(
                "UNPORTABLE_WRITE_PATH", f"Windows-reserved device name: {part!r}"
            )


def resolve_confined(wiki_root: Path, rel_path: str) -> Path:
    """Validate rel_path and resolve it to an absolute path confined to wiki_root.

    Rejects symlink escapes: every existing ancestor directory along the
    resolved path must itself resolve (realpath) to somewhere inside the
    wiki root's realpath.
    """
    validate_relative_path(rel_path)

    root_real = os.path.realpath(str(wiki_root))
    target = wiki_root.joinpath(*rel_path.replace("\\", "/").split("/"))

    # Walk the existing ancestor chain and confirm no symlink jumps outside root.
    check = target.parent
    while True:
        if check.exists():
            resolved = os.path.realpath(str(check))
            if resolved != root_real and not resolved.startswith(root_real + os.sep):
                raise PathSafetyError(
                    "PATH_ESCAPE", f"resolved path escapes wiki root: {check}"
                )
            break
        if check == check.parent:
            break
        check = check.parent

    target_real_parent = os.path.realpath(str(target.parent))
    if target_real_parent != root_real and not target_real_parent.startswith(root_real + os.sep):
        raise PathSafetyError("PATH_ESCAPE", f"resolved path escapes wiki root: {target}")

    if target.is_symlink():
        # is_symlink() is True for a dangling symlink too (it doesn't require
        # the link target to exist) -- checking .exists() first would let a
        # broken symlink slip past this guard.
        raise PathSafetyError("SYMLINK_TARGET", f"refusing to write through a symlink: {target}")

    return target


def sha256_file(path: Path) -> str:
    """Byte-exact SHA-256 of a file's contents. Always binary mode: text-mode
    reads normalize CRLF -> LF on some platforms/libraries, which makes the
    same file hash differently depending on where it was opened."""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def atomic_write(path: Path, content: str, encoding: str = "utf-8") -> None:
    """Write content to path atomically: write to a sibling temp file, fsync,
    then os.replace() over the target. Never leaves a partially written file
    at the real path."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.parent / f".{path.name}.tmp-{os.getpid()}"
    data = content.encode(encoding)
    with open(tmp_path, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    # Normalize permission bits so hashes/plans stay deterministic across platforms.
    try:
        os.chmod(tmp_path, stat.S_IRUSR | stat.S_IWUSR | stat.S_IRGRP | stat.S_IROTH)
    except OSError:
        pass
    os.replace(tmp_path, path)


def atomic_delete(path: Path) -> None:
    path = Path(path)
    if path.is_symlink():
        # Checked before .exists(): a dangling symlink reports exists() ==
        # False, which would otherwise fall through to the silent no-op
        # below and leave the broken symlink entry on disk.
        raise PathSafetyError("SYMLINK_TARGET", f"refusing to delete a symlink: {path}")
    if not path.exists():
        return
    os.remove(path)
