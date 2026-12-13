"""Offline entry point for the same built-in catalog as interactive help."""

import argparse
import json

from wowcli import command_help


def _display(result):
    if "sections" in result:
        sections = result["sections"]
        if not sections:
            if result["total_sections"]:
                print(f"No page {result['page']}. Choose a page from 1 to {result['total_pages']}.")
            else:
                print("No matching guide section. Check the local docs folder or try a shorter phrase.")
            return
        if "show" in result:
            row, = sections
            print(f"{row['guide']}#{row['anchor']}  (line {row['line']})\n")
            print(row["markdown"])
            return
        title = f"Guide sections ({len(sections)} of {result['total_sections']})"
        if result.get("total_pages", 0) > 1:
            title += f"  Page {result['page']} of {result['total_pages']}"
        print(title)
        for index, row in enumerate(sections, 1):
            print(f"\n  {index}. {row['title']}\n  {row['guide']}#{row['anchor']}  (line {row['line']})")
            if "excerpt" in row:
                print("  " + row["excerpt"])
        print("\nAdd show=N to read a numbered section on this page.")
        if result.get("next_page"):
            print(f"Use page={result['next_page']} with the same search for more results.")
        return
    if "topics" in result:
        topics = result["topics"]
        width = max(map(len, topics))
        print("Built-in command topics\n")
        for topic, count in topics.items():
            print(f"  {topic:<{width}}  {count:3d}")
        print("\nTry python -m wowcli help battle pets or python -m wowcli help jump")
        print("Find a guide with python -m wowcli help docs Dalaran well")
    elif result["commands"]:
        for topic, rows in result["commands"].items():
            print(f"[{topic}]")
            for usage in rows:
                print("  " + usage)
    else:
        print("No matching built-in command.")
        if result["suggestions"]:
            print("Try " + ", ".join(result["suggestions"]))
        print("Run python -m wowcli help topics to browse the catalog.")
    if references := result.get("target_references"):
        print("\nUnit references")
        for key, meaning in references.items():
            print(f"  {key:<15}  {meaning}")
    if guides := result.get("guides"):
        print("\nGuides")
        for guide in guides:
            print("  " + guide)


def run_help(argv):
    parser = argparse.ArgumentParser(
        prog="python -m wowcli help",
        description="Browse built-in game commands offline. Run help in a session for enabled plugins.",
        allow_abbrev=False,
    )
    parser.add_argument("query", nargs="*", metavar="WORD", help="topic, command, unit reference or docs [WORDS [page=N]] [show=N]")
    parser.add_argument("--all", action="store_true", help="show the full catalog instead of the topic list")
    parser.add_argument("--json", action="store_true", help="emit one command_help object for scripts")
    args = parser.parse_args(argv)
    if args.all and args.query:
        parser.error("--all does not take a query")
    try:
        result = command_help.lookup([] if args.all else args.query or ["topics"])
    except ValueError as exc:
        parser.error(str(exc))
    if args.json:
        print(json.dumps(result, ensure_ascii=True))
    else:
        _display(result)
    return 0 if result.get("topics") or result.get("sections") or result["commands"] else 1
