"""Path boundaries shared by HTTP handlers and model-callable file tools.

Managed filenames are references, never arbitrary host paths. Access control
and HTML isolation are separate roadmap tasks; this module is not a sandbox.
"""

import os
import re
from pathlib import Path, PurePosixPath, PureWindowsPath

import config


class InvalidPath(ValueError):
    pass


_RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)),
             *(f"LPT{i}" for i in range(1, 10))}


def validate_filename(value: str, *, allow_hidden: bool = False) -> str:
    if not isinstance(value, str) or not value or len(value) > 160:
        raise InvalidPath("Invalid filename")
    if (value in {".", ".."} or value[-1] in {" ", "."}
            or (value.startswith(".") and not allow_hidden)
            or not re.fullmatch(r"[\w .()\-]+", value)
            or value.split(".")[0].upper() in _RESERVED):
        raise InvalidPath("Invalid filename")
    return value


def validate_id(value: str) -> str:
    # Accept existing UUIDs and legacy test IDs without permitting path syntax.
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}", value):
        raise InvalidPath("Invalid identifier")
    return value


def confined_path(root, relative: str, *, nested: bool = False,
                  allow_hidden: bool = False) -> Path:
    if not isinstance(relative, str) or not relative or "\\" in relative:
        raise InvalidPath("Invalid relative path")
    if PurePosixPath(relative).is_absolute() or PureWindowsPath(relative).drive:
        raise InvalidPath("Absolute paths are not allowed")
    parts = relative.split("/")
    if not nested and len(parts) != 1:
        raise InvalidPath("Expected a filename")
    for part in parts:
        validate_filename(part, allow_hidden=allow_hidden)
    base = Path(root).absolute()
    # Reject symlinks in the managed root AND all descendants, even links that
    # currently point inside it. Root configuration itself is trusted.
    for parent in (base, *base.parents):
        if parent.is_symlink():
            raise InvalidPath("Symlinks are not allowed in managed paths")
    target = base
    for part in parts:
        target = target / part
        if target.is_symlink():
            raise InvalidPath("Symlinks are not allowed in managed paths")
    if not target.resolve().is_relative_to(base.resolve()):
        raise InvalidPath("Path is outside the managed directory")
    return target


def output_path(filename: str) -> Path:
    return confined_path(config.OUTPUT_DIR, filename)


def conversation_path(conv_id: str) -> Path:
    return confined_path(config.CONVERSATIONS_DIR, validate_id(conv_id) + ".json")


def resolve_file(reference: str) -> Path:
    """Support safe basenames and legacy outputs/name or uploads/name refs."""
    if not isinstance(reference, str):
        raise InvalidPath("Invalid file reference")
    parts = reference.split("/")
    roots = {"outputs": config.OUTPUT_DIR, "uploads": config.UPLOAD_DIR}
    if len(parts) == 2 and parts[0] in roots:
        candidates = [confined_path(roots[parts[0]], parts[1])]
    else:
        validate_filename(reference)
        candidates = [confined_path(root, reference) for root in roots.values()]
    for path in candidates:
        if path.is_file():
            return path
    raise FileNotFoundError("Managed file not found")


def open_new(path: Path, *, binary: bool = False):
    """Exclusive creation avoids overwriting an existing file or symlink."""
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(path, flags, 0o600)
    return os.fdopen(fd, "wb" if binary else "w", **({} if binary else {"encoding": "utf-8"}))
