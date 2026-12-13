"""Offline entry point for the same built-in catalog as interactive help."""

import argparse
import json

from wowcli import command_help


def _display(result):
    if "sections" in result:
        sections = result["sections"]
        if not sections:
            print("No matching guide section. Check the local docs folder or try a shorter phrase.")
            return
        print(f"Guide sections ({len(sections)} of {result['total_sections']})")
        for row in sections:
            print(f"\n  {row['title']}\n  {row['guide']}#{row['anchor']}  (line {row['line']})")
            if "excerpt" in row:
                print("  " + row["excerpt"])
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
    parser.add_argument("query", nargs="*", metavar="WORD", help="topic, command, unit reference or docs [WORDS]")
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
