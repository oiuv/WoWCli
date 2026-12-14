"""Check local guide navigation without requiring Git, a realm or extracted data."""

import re
import unittest
from pathlib import Path
from urllib.parse import unquote, urlsplit


ROOT = Path(__file__).resolve().parents[1]
INDEX = ROOT / "docs" / "README.md"
LINK = re.compile(r"\]\(([^)\s]+)\)")


def _prose(path):
    fence = None
    for line in path.read_text(encoding="utf-8").splitlines():
        if fence:
            if line.strip().startswith(fence):
                fence = None
        elif line.strip().startswith(("```", "~~~")):
            fence = line.strip()[:3]
        else:
            yield line


def _anchors(lines):
    # ATX headings, including inline code, inline links and repeated titles.
    found = set()
    for line in lines:
        heading = re.match(r"^#{1,6}\s+(.+)", line)
        if not heading:
            continue
        label = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", heading[1]).strip().lower()
        base = re.sub(r"[^\w -]", "", label).replace(" ", "-")
        slug = base
        suffix = 0
        while slug in found:
            suffix += 1
            slug = f"{base}-{suffix}"
        found.add(slug)
    return found


class DocumentationTests(unittest.TestCase):
    def test_only_the_index_and_common_entry_points_are_at_the_root(self):
        self.assertEqual({p.name for p in INDEX.parent.glob("*.md")},
                         {"README.md", "quest-discovery.md", "combat-state.md", "travel.md"})

    def test_moved_sections_preserve_the_original_fragment(self):
        for filename, count in (("travel.md", 59), ("combat-state.md", 42),
                                ("gameplay/pvp.md", 18), ("gameplay/npc-services.md", 9), ("quest-discovery.md", 11),
                                ("gameplay/group.md", 14)):
            page = INDEX.parent / filename
            prose = "\n".join(_prose(page))
            routes = re.findall(r'<a name="([\w-]+)"></a>\[[^\]]+\]\(([^)]+)\)', prose)
            self.assertGreaterEqual(len({old for old, _ in routes}), count, filename)
            for old, link in routes:
                with self.subTest(page=filename, old=old):
                    self.assertEqual(urlsplit(link).fragment, old)

    def test_local_links_anchors_and_guide_index(self):
        guides = set(INDEX.parent.rglob("*.md"))
        roots = {"README.md", "AGENTS.md", "FEATURES.md", "navpath/README.md", "plugins_local/README.md"}
        pages = {p: list(_prose(p)) for p in guides | {ROOT / name for name in roots}}
        anchors = {p: _anchors(lines) for p, lines in pages.items()}
        for page, lines in pages.items():
            for name in re.findall(r'<a name="([\w-]+)"></a>', "\n".join(lines)):
                self.assertNotIn(name, anchors[page], (page, name))
                anchors[page].add(name)
        indexed = set()
        for page, lines in pages.items():
            columns = None
            for line in lines:
                if line.startswith("|") and line.rstrip().endswith("|"):
                    count = len(re.findall(r"(?<!\\)\|", line)) - 1
                    if columns is not None:
                        self.assertEqual(count, columns, (page.relative_to(ROOT), line))
                    columns = count
                else:
                    columns = None
            for href in LINK.findall("\n".join(lines)):
                link = urlsplit(href)
                if link.scheme or link.netloc:
                    continue
                target = (page.parent / unquote(link.path)).resolve() if link.path else page
                with self.subTest(page=page.relative_to(ROOT), href=href):
                    self.assertTrue(target.is_relative_to(ROOT), "Local link leaves the repository")
                    if target.is_dir():
                        target = target / "README.md"
                    self.assertTrue(target.is_file(), "Local link has no target")
                    if link.fragment:
                        self.assertIn(unquote(link.fragment), anchors.get(target, set()))
                    if page == INDEX:
                        indexed.add(target)
        self.assertEqual(sorted(str(p.relative_to(ROOT)) for p in guides - indexed - {INDEX}), [],
                         "Add missing guides to docs/README.md")
