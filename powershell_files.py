"""Bounded text operations for local Windows projects."""

import asyncio
import codecs
import ctypes
import os
import re
import tempfile
from pathlib import Path
from threading import Lock
from typing import Annotated

from pydantic import Field

MAX_CHARS = 16000
MAX_BYTES = 8 * 1024 * 1024
SKIP = {".git", ".venv", "node_modules", "__pycache__"}
edit_lock = Lock()
Positive = Annotated[int, Field(ge=1)]
Nonempty = Annotated[str, Field(min_length=1)]


def load_text(path):
    with path.open("rb") as stream:
        data = stream.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ValueError("File exceeds 8 MiB")
    encoding = "utf-8"
    if data.startswith(codecs.BOM_UTF8):
        encoding = "utf-8-sig"
    elif data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        encoding = "utf-16"
    text = data.decode(encoding)
    if "\0" in text:
        raise ValueError("Binary file")
    return data, text


def read_range(path, start, end):
    if end is not None and end < start:
        raise ValueError("end_line must be at least start_line")
    _, text = load_text(Path(path))
    lines = text.splitlines(keepends=True)
    selected = "".join(lines[start - 1:end])
    return dict(text=selected[:MAX_CHARS], total_lines=len(lines),
                truncated=len(selected) > MAX_CHARS)


async def read_file(path: Nonempty, start_line: Positive = 1, end_line: Positive | None = None) -> dict:
    """Read inclusive 1-based lines of a text file. Returns at most 16,000 characters."""
    return await asyncio.to_thread(read_range, path, start_line, end_line)


def replace_text(path, old_text, new_text, replace_all):
    path = Path(path).resolve(strict=True)
    with edit_lock:
        data, text = load_text(path)
        if path.stat().st_nlink > 1:
            raise ValueError("Cannot replace a hard-linked file safely")
        # Accept LF input from clients editing a uniformly CRLF file.
        if "\r\n" in text and "\n" not in text.replace("\r\n", ""):
            old_text = old_text.replace("\r\n", "\n").replace("\n", "\r\n")
            new_text = new_text.replace("\r\n", "\n").replace("\n", "\r\n")
        count = text.count(old_text)
        if not count:
            raise ValueError("No match. Read the current file before retrying.")
        if not replace_all and text.find(old_text, text.index(old_text) + 1) >= 0:
            raise ValueError("Multiple matches. Include more context or set replace_all.")
        if len(text) + count * (len(new_text) - len(old_text)) > MAX_BYTES:
            raise ValueError("Result exceeds 8 MiB")
        updated = text.replace(old_text, new_text)
        if data.startswith(codecs.BOM_UTF16_LE):
            payload = codecs.BOM_UTF16_LE + updated.encode("utf-16-le")
        elif data.startswith(codecs.BOM_UTF16_BE):
            payload = codecs.BOM_UTF16_BE + updated.encode("utf-16-be")
        else:
            payload = updated.encode("utf-8-sig" if data.startswith(codecs.BOM_UTF8) else "utf-8")
        if len(payload) > MAX_BYTES:
            raise ValueError("Result exceeds 8 MiB")
        if payload != data:
            with tempfile.NamedTemporaryFile(dir=path.parent, delete_on_close=False) as tmp:
                tmp.write(payload)
                tmp.close()
                if load_text(path)[0] != data:
                    raise ValueError("File changed during edit. Read it again.")
                # Windows ReplaceFile preserves the target's ACL and alternate streams.
                if not ctypes.windll.kernel32.ReplaceFileW(str(path), tmp.name, None, 0, None, None):
                    raise ctypes.WinError()
        return dict(replacements=count, changed=payload != data)


async def edit_file(path: Nonempty, old_text: Nonempty, new_text: str, replace_all: bool = False) -> dict:
    """Replace one literal match in an existing file. Use replace_all for all matches."""
    return await asyncio.to_thread(replace_text, path, old_text, new_text, replace_all)


def search(path, pattern, glob, context, max_results, case_sensitive):
    root = Path(path).resolve(strict=True)
    regex = re.compile(pattern, 0 if case_sensitive else re.IGNORECASE)
    result = dict(matches=[], skipped=0, truncated=False)
    remaining = MAX_CHARS

    def candidates():
        if root.is_file():
            yield root
            return
        for folder, dirs, files in root.walk():
            dirs[:] = sorted(d for d in dirs if d not in SKIP and not (folder / d).is_junction())
            for name in sorted(files):
                file = folder / name
                if file.match(glob) and not file.is_symlink():
                    yield file

    for file in candidates():
        try:
            _, text = load_text(file)
        except (OSError, ValueError):
            result["skipped"] += 1
            continue
        lines = text.splitlines()
        for index, line in enumerate(lines):
            match = regex.search(line)
            if not match:
                continue
            start = max(0, index - context)
            excerpt = []
            for number in range(start, min(len(lines), index + context + 1)):
                offset = max(0, match.start() - 120) if number == index else 0
                excerpt.append(lines[number][offset:offset + 500])
            name = str(file.relative_to(root)) if file != root else file.name
            snippet = "\n".join(excerpt)
            remaining -= len(snippet) + len(name)
            if remaining < 0 or len(result["matches"]) >= max_results:
                result["truncated"] = True
                return result
            result["matches"].append(dict(path=name, line=index + 1, start_line=start + 1, text=snippet))
    return result


async def search_content(
    path: Nonempty, pattern: Nonempty, glob: str = "*",
    context: Annotated[int, Field(ge=0, le=5)] = 0,
    max_results: Annotated[int, Field(ge=1, le=100)] = 20,
    case_sensitive: bool = False,
) -> dict:
    """Search a file or directory recursively by line using Python regex. Optional glob e.g. *.py."""
    return await asyncio.to_thread(search, path, pattern, glob, context, max_results, case_sensitive)
