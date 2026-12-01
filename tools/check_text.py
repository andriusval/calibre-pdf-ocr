#!/usr/bin/env python3
# Checks the text of an issue, a pull request or a commit message against the rules in CONTRIBUTING.md.
import argparse
import json
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
CHECKER = os.path.join(HERE, "ste100_check.py")
MARKER = "<!-- text-check -->"
FENCE = "~~~"

# GitHub keeps an uploaded file under one of these hosts, so a link there with a book or archive extension is an upload.
UPLOAD = re.compile(
    r"https?://(?:github\.com/(?:user-attachments/(?:files|assets)|[^/\s]+/[^/\s]+/files)"
    r"|[\w.-]*githubusercontent\.com)/[^\s)\]>\"']+?\.(?:pdf|djvu?|epub|mobi|azw3?|cbz|cbr|tiff?|zip|7z|rar|tar|gz|xz)\b",
    re.I)
# The same lines that the commit-msg hook of the maintainers rejects.
ATTRIBUTION = re.compile(
    r"(^\s*(co-authored-by|co-developed-by|assisted-by|generated-by|ai-assisted-by)\s*:.*"
    r"(claude|anthropic|openai|chatgpt|gpt|copilot|gemini|cursor|codex|devin|\bai\b|bot\b))"
    r"|noreply@anthropic\.com|generated (with|by) .*(claude|anthropic|chatgpt|copilot|gemini|codex|cursor)"
    r"|claude\.(com|ai)/(claude-)?code|\U0001F916",
    re.I | re.M)
HTML_COMMENT = re.compile(r"<!--.*?-->", re.S)
# Issue forms write these lines for us, so they are not the text of the author.
FORM_NOISE = re.compile(r"^\s*(_No response_|- \[[ xX]\] .*)\s*$", re.M)


def clean(text):
    text = HTML_COMMENT.sub("", text.replace("\r\n", "\n"))
    return FORM_NOISE.sub("", text)


def writing_findings(text):
    r = subprocess.run([sys.executable, CHECKER, "--json", "-"], input=text,
                       capture_output=True, text=True)
    try:
        return json.loads(r.stdout)["findings"]
    except (ValueError, KeyError):
        return [{"line": 0, "rule": "CHECKER", "severity": "error",
                 "detail": "the writing check did not run: " + (r.stderr.strip() or r.stdout.strip())[:200],
                 "excerpt": ""}]


def check(text, kind):
    problems, notes = [], []
    uploads = sorted(set(m.group(0) for m in UPLOAD.finditer(text)))
    if uploads:
        problems.append("The text links to an uploaded book, scan or archive file. Remove the file from the "
                        + kind + ". We do not accept PDF files of other persons, see CONTRIBUTING.md:")
        problems.extend("  - " + u for u in uploads)
    for m in ATTRIBUTION.finditer(text):
        end = text.find("\n", m.end())
        line = text[text.rfind("\n", 0, m.start()) + 1:end if end >= 0 else len(text)]
        problems.append("Remove the AI attribution line: " + line.strip()[:100])
    for f in writing_findings(clean(text)):
        line = "line {}: {} {}: {}".format(f["line"], f["severity"], f["rule"], f["detail"])
        if f.get("excerpt"):
            line += " (" + f["excerpt"] + ")"
        (problems if f["severity"] == "error" else notes).append(line)
    return problems, notes


def report(kind, problems, notes):
    out = [MARKER]
    if not problems and not notes:
        out.append("The text check found no problems. Thank you.")
        return "\n".join(out)
    out.append("The text check found these items. See CONTRIBUTING.md for the rules.")
    out.append("Edit the " + kind + " to fix the errors, and the check runs again.")
    if problems:
        out += ["", "Errors:", FENCE] + problems + [FENCE]
    if notes:
        out += ["", "Warnings (fix them if you can):", FENCE] + notes + [FENCE]
    return "\n".join(out)


def main():
    ap = argparse.ArgumentParser(description="Check an issue, a pull request or a commit message text.")
    ap.add_argument("kind", choices=["issue", "pull request", "commit message"])
    ap.add_argument("file", help="the text, or - for stdin")
    ap.add_argument("--report", help="write a Markdown report to this file")
    args = ap.parse_args()
    if args.file == "-":
        text = sys.stdin.read()
    else:
        with open(args.file, encoding="utf-8", errors="replace") as f:
            text = f.read()
    problems, notes = check(text, args.kind)
    body = report(args.kind, problems, notes)
    if args.report:
        with open(args.report, "w", encoding="utf-8") as f:
            f.write(body + "\n")
    print(body)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
