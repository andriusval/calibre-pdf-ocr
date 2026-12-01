#!/usr/bin/env python3
# Lists the issues with the most words in common with a new issue, so that the reporter can find a duplicate.
import argparse
import json
import re
import sys

WORD = re.compile(r"[a-z][a-z0-9_.+-]{2,}")
# Words of the issue forms and common English words tell nothing about the topic.
STOP = set("""
the and for with that this from not but are was were you your our has have had can cannot does did
when then than what which who how why all any each one two its into out about after before also only
plugin calibre pdf issue problem result results expected actual steps version versions log conversion
convert converted file files page pages book books ocr engine type yes some there their them they
read searched open closed same similar words link links contributing.md attach attached scan default
options option response windows linux macos text
""".split())


def words(text):
    return {w.strip(".-+") for w in WORD.findall((text or "").lower())} - STOP


def score(new, old, new_title, old_title):
    if not new or not old:
        return 0.0
    body = len(new & old) / len(new | old)
    title = words(new_title) & words(old_title)
    return body + 0.15 * len(title)


def main():
    ap = argparse.ArgumentParser(description="List similar issues as Markdown.")
    ap.add_argument("issues", help="JSON from: gh issue list --state all --json number,title,body,state,url")
    ap.add_argument("text", help="the title and the body of the new issue")
    ap.add_argument("--number", type=int, default=0, help="the number of the new issue")
    ap.add_argument("--limit", type=int, default=5)
    ap.add_argument("--min-score", type=float, default=0.12)
    args = ap.parse_args()
    with open(args.issues, encoding="utf-8") as f:
        issues = json.load(f)
    with open(args.text, encoding="utf-8") as f:
        text = f.read()
    title = text.split("\n", 1)[0]
    new = words(text)
    ranked = []
    for i in issues:
        if i["number"] == args.number:
            continue
        s = score(new, words(i["title"] + "\n" + (i.get("body") or "")), title, i["title"])
        if s >= args.min_score:
            ranked.append((s, i))
    ranked.sort(key=lambda x: -x[0])
    if not ranked:
        return 0
    print("\nThese issues have a similar text. If one of them has the same problem, add your data there and close this issue.")
    for s, i in ranked[:args.limit]:
        print("- #{} {} ({})".format(i["number"], i["title"], i["state"].lower()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
