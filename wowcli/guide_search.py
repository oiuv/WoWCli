"""Find a command, name or ID in local Markdown guides without a search index."""

from pathlib import Path
import re


ROOT = Path(__file__).resolve().parents[1]
LIMIT = 10
HEADING = re.compile(r"^(#{1,6})\s+(.+)")
LINK = re.compile(r"\[([^\]]+)\]\([^)]+\)")
NAMED_ANCHOR = re.compile(r'<a name="[\w-]+"></a>')


def sections(lines):
    """Yield each heading, GitHub fragment, source line and lines up to the next heading."""
    seen = set()
    start, fence = 0, None
    for number, raw in enumerate(lines, 1):
        if fence:
            if raw.lstrip().startswith(fence):
                fence = None
            continue
        if raw.lstrip().startswith(("```", "~~~")):
            fence = raw.lstrip()[:3]
            continue
        match = HEADING.match(raw)
        if not match:
            continue
        if start:
            yield title, slug, start, lines[start:number - 1]
        start = number
        title = LINK.sub(r"\1", match[2]).strip()
        base = re.sub(r"[^\w -]", "", title.lower()).replace(" ", "-")
        slug = base
        suffix = 0
        while slug in seen:
            suffix += 1
            slug = f"{base}-{suffix}"
        seen.add(slug)
    if start:
        yield title, slug, start, lines[start:]


def _match(pattern, title, body, keywords):
    if pattern.fullmatch(title):
        return 0, title
    if pattern.search(title):
        return 1, title
    if keywords and keywords.issubset(re.findall(r"\w+", title.casefold())):
        return 2, title
    first = None
    for line in body:
        line = LINK.sub(r"\1", NAMED_ANCHOR.sub("", line)).strip()
        if match := pattern.search(line):
            # Prefer a direct example over a passing reference in prose.
            if not line[:match.start()].strip(" |-*`"):
                return 3, line
            rank = 4 if line[:match.start()].endswith("`") else 5
            if first is None or rank < first[0]:
                first = rank, line
    return first or (None, None)


def _excerpt(pattern, line):
    if len(line) <= 180:
        return line
    start = max(0, min(len(line) - 180, pattern.search(line).start() - 55))
    return ("..." if start else "") + line[start:start + 180] + ("..." if start + 180 < len(line) else "")


def _query(words):
    parts = words.split()
    options = {}
    for part in parts:
        key, sep, number = part.partition("=")
        key = key.casefold()
        if not sep or key not in ("page", "show"):
            if options:
                raise ValueError("put page=N and show=N after the guide search words")
            continue
        if key in options or not number.isdecimal() or int(number) < 1:
            raise ValueError(f"use {key}=N once with a positive whole number")
        options[key] = int(number)
    if options:
        words = " ".join(parts[:-len(options)]).strip('"').strip()
    if "page" in options and not words:
        raise ValueError("page=N requires a guide search, for example help docs cast page=2")
    return words, options.get("page", 1), options.get("show")


def search(words):
    """With no words, return the categories in docs/README.md."""
    words, page, show = _query(words)
    docs = ROOT / "docs"
    index = docs / "README.md"
    paths = [index]
    pattern = None
    keywords = set()
    if words:
        # Match literal commands, IDs and punctuation as before. Only relax plain heading searches.
        parts = words.casefold().split()
        if len(set(parts)) > 1 and all(part.isalpha() for part in parts):
            keywords = set(parts)
        phrase = r"[\s-]+".join(re.escape(part) for part in words.split())
        pattern = re.compile(r"(?<!\w)" + phrase + r"(?!\w)", re.I)
        paths = [p for p in sorted(docs.rglob("*.md")) if p != index]
        paths.extend(ROOT / name for name in ("README.md", "navpath/README.md", "plugins_local/README.md"))

    results = []
    for path in paths:
        if not path.resolve().is_relative_to(ROOT):
            continue
        try:
            lines = path.read_text(encoding="utf-8").splitlines()
        except (OSError, UnicodeError):
            continue
        guide = path.relative_to(ROOT).as_posix()
        for title, anchor, number, body in sections(lines):
            if pattern:
                rank, match = _match(pattern, title, body, keywords)
                if rank is None:
                    continue
            elif lines[number - 1].startswith("## "):
                rank, match = 0, title
            else:
                continue
            row = {"title": title, "guide": guide, "anchor": anchor, "line": number}
            if rank >= 3:
                row["excerpt"] = _excerpt(pattern, match)
            results.append((rank, row, lines[number - 1], body))

    results.sort(key=lambda pair: pair[0])
    count = len(results)
    pagination = {}
    if pattern:
        pages = (count + LIMIT - 1) // LIMIT
        pagination = {"page": page, "page_size": LIMIT, "total_pages": pages,
                      "next_page": page + 1 if page < pages else None}
        results = results[(page - 1) * LIMIT:page * LIMIT]
    if show and results:
        if show > len(results):
            raise ValueError(f"choose show=N from 1 to {len(results)} on this page")
        _, row, heading, body = results[show - 1]
        row["markdown"] = "\n".join([heading, *body]).rstrip("\n")
        pagination["show"] = show
        selected = [row]
    else:
        selected = [row for _, row, _, _ in results]
    return {"sections": selected, "total_sections": count, **pagination,
            "guides": list(dict.fromkeys(row["guide"] for row in selected))}
