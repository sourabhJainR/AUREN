"""Root-confined filesystem operations for AUREN workspace adapters.

POSIX uses directory descriptors and O_NOFOLLOW. Windows uses native NT
handle-relative opens, rejects reparse points on opened handles, and denies
delete sharing while traversing directories to prevent replacement races.
Neither adapter is a substitute for an OS sandbox for untrusted code.
"""
from __future__ import annotations

import errno
import os
import stat
from pathlib import Path, PurePosixPath
from typing import BinaryIO, Iterator, TextIO

from .agent_execution_guard import enforce_agent_resource_scope
from .canonical_execution_plan import enforce_execution_plan_write
from .context_streaming import InputChunk, iter_stream_chunks


def _relative_parts(relative_path: str | Path) -> tuple[str, ...]:
    if not isinstance(relative_path, (str, Path)):
        raise ValueError("workspace path must be a relative string or Path")
    raw = str(relative_path)
    if not raw or "\x00" in raw:
        raise ValueError("workspace path must be non-empty and contain no NUL")
    normalized = raw.replace("\\", "/")
    candidate = PurePosixPath(normalized)
    if candidate.is_absolute() or (candidate.parts and ":" in candidate.parts[0]):
        raise PermissionError("absolute workspace paths are forbidden")
    parts = candidate.parts
    if not parts or any(part in {"", ".", ".."} for part in parts):
        raise PermissionError("workspace path traversal is forbidden")
    return tuple(parts)


def resolve_workspace_path(root: str | Path, relative_path: str | Path) -> Path:
    """Resolve a workspace-relative path and reject existing symlink components."""
    workspace = Path(root).expanduser().resolve(strict=True)
    if not workspace.is_dir():
        raise NotADirectoryError("workspace root must be a directory")
    parts = _relative_parts(relative_path)
    enforce_agent_resource_scope(PurePosixPath(*parts).as_posix())
    current = workspace
    for index, part in enumerate(parts):
        current = current / part
        if current.is_symlink():
            raise PermissionError("workspace symlink traversal is forbidden")
        if index < len(parts) - 1 and current.exists() and not current.is_dir():
            raise NotADirectoryError("workspace parent component is not a directory")
    resolved = current.resolve(strict=False)
    if resolved == workspace or workspace not in resolved.parents:
        raise PermissionError("workspace path escapes the declared root")
    return resolved


def _open_posix(root: Path, parts: tuple[str, ...], mode: str, create_parents: bool) -> int:
    if not hasattr(os, "O_NOFOLLOW") or not hasattr(os, "O_DIRECTORY"):
        raise PermissionError("race-resistant workspace file access is unavailable on this platform")
    writing = any(flag in mode for flag in ("w", "a", "x"))
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    parent_fd = os.open(root, flags)
    try:
        for part in parts[:-1]:
            try:
                child_fd = os.open(part, flags, dir_fd=parent_fd)
            except FileNotFoundError:
                if not create_parents or not writing:
                    raise
                os.mkdir(part, mode=0o700, dir_fd=parent_fd)
                child_fd = os.open(part, flags, dir_fd=parent_fd)
            os.close(parent_fd)
            parent_fd = child_fd

        if mode in {"r", "rt"}:
            file_flags = os.O_RDONLY
        elif mode == "rb":
            file_flags = os.O_RDONLY
        elif mode in {"w", "wt"}:
            file_flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC
        elif mode == "wb":
            file_flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC
        elif mode in {"a", "at"}:
            file_flags = os.O_WRONLY | os.O_CREAT | os.O_APPEND
        elif mode == "ab":
            file_flags = os.O_WRONLY | os.O_CREAT | os.O_APPEND
        elif mode in {"x", "xt"}:
            file_flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
        elif mode == "xb":
            file_flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
        else:
            raise ValueError("unsupported workspace file mode")
        descriptor = os.open(parts[-1], file_flags | os.O_NOFOLLOW, 0o600, dir_fd=parent_fd)
        if not writing and not stat.S_ISREG(os.fstat(descriptor).st_mode):
            os.close(descriptor)
            raise PermissionError("workspace file must be a regular file")
        return descriptor
    finally:
        os.close(parent_fd)


def open_workspace_file(
    root: str | Path,
    relative_path: str | Path,
    mode: str = "r",
    *,
    create_parents: bool = False,
) -> BinaryIO | TextIO:
    """Open a workspace file while refusing absolute paths and symlink traversal."""
    workspace = Path(root).expanduser().resolve(strict=True)
    if not workspace.is_dir():
        raise NotADirectoryError("workspace root must be a directory")
    parts = _relative_parts(relative_path)
    enforce_agent_resource_scope(PurePosixPath(*parts).as_posix())
    if any(flag in mode for flag in ("w", "a", "x", "+")):
        enforce_execution_plan_write(PurePosixPath(*parts).as_posix(), root=workspace)
    if os.name == "posix":
        try:
            descriptor = _open_posix(workspace, parts, mode, create_parents)
        except OSError as exc:
            if exc.errno in {errno.ELOOP, errno.ENOTDIR}:
                raise PermissionError("symlink traversal is forbidden") from exc
            raise
        return os.fdopen(descriptor, mode) if "b" in mode else os.fdopen(descriptor, mode, encoding="utf-8")
    from ._windows_handle_filesystem import open_workspace_file as open_windows_workspace_file

    return open_windows_workspace_file(workspace, parts, mode, create_parents)


def read_workspace_text(root: str | Path, relative_path: str | Path) -> str:
    with open_workspace_file(root, relative_path, "r") as stream:
        return stream.read()



def iter_workspace_text_chunks(
    root: str | Path,
    relative_path: str | Path,
    *,
    max_chars: int = 12_000,
    overlap_chars: int = 300,
    read_chars: int = 16_384,
) -> Iterator[InputChunk]:
    """Stream a workspace file through the same root-confined open boundary.

    The open descriptor is retained for the duration of iteration, so callers
    never resolve an untrusted workspace path and then reopen it by pathname.
    """
    with open_workspace_file(root, relative_path, "r") as stream:
        yield from iter_stream_chunks(stream, max_chars=max_chars, overlap_chars=overlap_chars,
                                      read_chars=read_chars)


def read_workspace_bytes(root: str | Path, relative_path: str | Path) -> bytes:
    with open_workspace_file(root, relative_path, "rb") as stream:
        return stream.read()


def write_workspace_text(root: str | Path, relative_path: str | Path, content: str) -> Path:
    if not isinstance(content, str):
        raise TypeError("workspace text content must be a string")
    # Normalize incoming tool text to LF, then preserve a file's existing
    # uniform CRLF convention and UTF-8 BOM when rewriting that file.
    normalized = content.replace("\r\n", "\n").replace("\r", "\n")
    workspace = Path(root).expanduser().resolve(strict=True)
    target = resolve_workspace_path(workspace, relative_path)
    if target.exists():
        previous = read_workspace_bytes(workspace, relative_path)
        has_bom = previous.startswith(b"\xef\xbb\xbf")
        body = previous[3:] if has_bom else previous
        crlf_count = body.count(b"\r\n")
        lf_count = body.count(b"\n")
        if crlf_count and crlf_count == lf_count:
            normalized = normalized.replace("\n", "\r\n")
        if has_bom and not normalized.startswith("\ufeff"):
            normalized = "\ufeff" + normalized
    with open_workspace_file(root, relative_path, "wb", create_parents=True) as stream:
        stream.write(normalized.encode("utf-8"))
        stream.flush()
        if hasattr(stream, "fileno"):
            os.fsync(stream.fileno())
    return target


__all__ = [
    "iter_workspace_text_chunks",
    "open_workspace_file",
    "read_workspace_bytes",
    "read_workspace_text",
    "resolve_workspace_path",
    "write_workspace_text",
]
