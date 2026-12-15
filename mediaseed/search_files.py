"""Read bounded display names from metadata. Never use them as filesystem paths."""

import re


def safe_entry(path, size):
    if (not isinstance(path, str) or not 1 <= len(path) <= 1024
            or re.search(r"[\\\x00-\x1f\x7f\u202a-\u202e\u2066-\u2069]|^[a-zA-Z]:", path)
            or any(p in {"", ".", ".."} for p in path.split("/"))
            or type(size) is not int or not 0 <= size < 2**63):
        return None
    return {"path": path, "size": size}


def manifest(entries, count=0):
    rows = []
    remaining, total = 96 * 1024, 0
    for path, size in entries:
        total += 1
        if remaining <= 0 or len(rows) >= 512:
            continue
        row = safe_entry(path, size)
        if row:
            remaining -= len(path.encode("utf-8")) + 48
            if remaining >= 0:
                rows.append(row)
    declared = count if type(count) is int and total <= count <= 1000000 else total
    return {"files": rows, "fileCount": declared, "truncated": declared != len(rows)}


def file_manifest(info):
    def name(component):
        if not isinstance(component, bytes) or b"/" in component:
            return ""
        return component.decode("utf-8", errors="replace")

    def ordinary(item):
        flags = item.get(b"attr", b"")
        return (isinstance(flags, bytes) and b"p" not in flags and b"l" not in flags
                and b"symlink path" not in item)

    def visit(branch, parts):
        for key, child in branch.items():
            if not isinstance(child, dict):
                continue
            if key:
                yield from visit(child, [*parts, name(key)])
            elif parts and ordinary(child):
                yield "/".join(parts), child.get(b"length")

    def entries():
        root = name(info.get(b"name.utf-8", info.get(b"name")))
        if b"file tree" in info:
            yield from visit(info[b"file tree"], [])
        elif b"files" in info:
            for item in info[b"files"]:
                parts = item.get(b"path.utf-8", item.get(b"path"))
                if isinstance(parts, list) and parts and ordinary(item):
                    yield "/".join([root, *map(name, parts)]), item.get(b"length")
        elif ordinary(info):
            yield root, info.get(b"length")

    return manifest(entries())
