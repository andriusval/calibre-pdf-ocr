#!/usr/bin/env python3
"""Check English text against the ASD-STE100 writing rules of this project.

The rules are in CONTRIBUTING.md. This script checks the mechanical part of them.
It does not check the approved-word dictionary, so a clean run means that the text
follows the writing rules. It does not mean that the text is "ASD-STE100 compliant".

Usage:
  ste100_check.py FILE [FILE ...]        # .py -> comments, .md and other files -> prose
  ste100_check.py --diff REV             # lines added since REV, for example origin/main
  ste100_check.py -                      # read prose from stdin
  ste100_check.py --json FILE

Two files next to this script extend it:
  ste100-allow-ing.txt   one word per line, -ing words that are real nouns here
  ste100-terms.tsv       preferred<TAB>avoided, one pair per line
"""

import argparse
import json
import os
import re
import sys

# --------------------------------------------------------------------------
# Rules
# --------------------------------------------------------------------------

RULES = {
    "LEN":         ("error", "Sentence over the word limit (20 in a step, 25 elsewhere)"),
    "PARA":        ("error", "Paragraph over 6 sentences"),
    "PERFECT":     ("error", "Perfect tense; use a simple tense"),
    "PROGRESSIVE": ("error", "Progressive tense; use a simple tense"),
    "ING":         ("warn",  "-ing form used as a verb, noun or modifier"),
    "THAT":        ("error", "Dropped 'that' after make sure / ensure / verify / check"),
    "PASSIVE":     ("warn",  "Passive voice; an instruction must be a command"),
    "TWO-ACT":     ("warn",  "Two instructions in one sentence; split it"),
    "NOUNS":       ("warn",  "Noun cluster over 3 words"),
    "SLANG":       ("warn",  "Slang, idiom or metaphor"),
    "TERMS":       ("warn",  "Two names used for the same concept"),
    "CONTRACTION": ("warn",  "Contraction (allowed under the customer profile)"),
    "BLOCK":       ("error", "Block or doc comment; write one-line // (C/C++) or # (Python) only"),
    "ONE-SENT":    ("error", "Comment over one sentence"),
    "COMMENT-RUN": ("error", "Consecutive comment lines; a comment is one line"),
}

# Words that end in -ing but are not gerunds, plus domain nouns this project
# owns. A capitalised -ing word that is not sentence-initial is treated as a
# technical name and skipped as well.
ING_ALLOWED = {
    # not gerunds at all
    "thing", "things", "string", "strings", "during", "nothing", "something",
    "anything", "everything", "king", "ring", "rings", "spring", "bring",
    "substring", "substrings",
    "sing", "wing", "wings", "swing", "along", "among", "ceiling", "sterling",
    "ping", "morning", "evening", "willing", "missing", "sibling", "siblings",
    "being", "screening", "screenings", "opening", "openings", "ending",
    # project and product nouns
    "showing", "showings", "booking", "bookings", "trailering", "setting",
    "settings", "mapping", "mappings", "warning", "warnings", "logging",
    "encoding", "tooling", "timing", "padding", "heading", "headings",
    "listing", "listings", "building", "meeting", "meetings", "training",
    "pricing", "testing", "scheduling", "engineering", "onboarding",
    "branding", "casing", "rating", "ratings", "streaming", "masking",
    "naming", "versioning", "staging", "routing", "polling", "throttling",
    "handling", "processing", "reporting", "monitoring", "tracking",
    "writing", "meaning", "wording", "reading", "finding", "findings",
    "understanding", "reasoning", "beginning", "spelling", "ranking",
    "grouping", "ordering", "sizing", "offering", "wiring",
    "existing", "remaining", "following", "leading", "outstanding",
    "ongoing", "corresponding", "underlying", "incoming", "outgoing",
    "pending", "matching", "resulting", "surrounding", "standing",
    "neighbouring", "neighboring", "preceding", "upcoming", "forthcoming",
}

# after have/has these read as adjectives, not as a perfect tense:
# "the dialog has required fields", not "has required".  A preceding "been"
# settles it the other way, so "has been required" still counts as perfect.
ADJECTIVAL_PARTICIPLES = {
    "required", "limited", "detailed", "advanced", "related", "dedicated",
    "restricted", "fixed", "mixed", "complicated", "reduced", "increased",
    "improved", "associated", "shared", "combined", "separated", "extended",
    "expected", "supported", "reserved", "preferred", "qualified",
}

IRREGULAR_PARTICIPLES = {
    "known", "written", "shown", "sent", "built", "given", "taken", "made",
    "found", "kept", "held", "set", "put", "read", "run", "done", "seen",
    "drawn", "thrown", "caught", "brought", "bought", "left", "lost", "meant",
    "met", "paid", "said", "sold", "told", "spent", "split", "cut", "hit",
    "let", "shut", "cast", "chosen", "driven", "risen", "broken", "spoken",
    "frozen", "hidden", "forgotten", "got", "gotten", "begun", "become",
}

IMPERATIVE_VERBS = {
    "open", "click", "select", "set", "add", "remove", "run", "check", "make",
    "verify", "confirm", "enter", "choose", "save", "close", "delete",
    "create", "update", "deploy", "restart", "use", "do", "ensure", "go",
    "navigate", "press", "type", "wait", "copy", "paste", "install", "start",
    "stop", "read", "write", "call", "send", "apply", "revert", "merge",
    "push", "pull", "build", "test", "keep", "put", "give", "find", "split",
    "rewrite", "move", "cut", "pick", "quote", "name", "state", "report",
    "follow", "leave", "avoid", "note", "see", "refer", "replace", "scroll",
    "expand", "collapse", "upload", "download", "export", "import", "filter",
    "sort", "clear", "reset", "cancel", "submit", "approve", "reject", "link",
}

SLANG = [
    "falls over", "fall over", "fell over", "kick off", "kicks off",
    "under the hood", "a bunch of", "nail down", "blow up", "blows up",
    "blew up", "gotcha", "hand-wavy", "in the weeds", "low-hanging fruit",
    "moving parts", "out of the box", "ballpark", "rule of thumb",
    "back of the envelope", "smoke test",  # smoke test is jargon, name the check
    "wonky", "flaky", "borked", "hosed", "janky",
]

# Concepts this project has decided on one name for. Both members appearing in
# one document means the text switched names mid-way.
DEFAULT_TERM_PAIRS = [
    ("sign in", "log in"),
    ("email", "e-mail"),
]

ABBREVIATIONS = {
    "e.g.", "i.e.", "etc.", "vs.", "approx.", "cf.", "fig.", "no.", "dr.",
    "mr.", "ms.", "mrs.", "a.m.", "p.m.", "inc.", "ltd.", "st.", "al.",
}

MASK = "TERM"


# --------------------------------------------------------------------------
# Masking and sentence splitting
# --------------------------------------------------------------------------

def mask_spans(text):
    """Replace things that are not English words with a single token."""
    text = re.sub(r"`[^`]*`", MASK, text)                       # inline code
    text = re.sub(r"https?://\S+", MASK, text)                  # urls
    text = re.sub(r"\{\d*\}", MASK, text)                       # {} and {0}
    text = re.sub(r"\$\{[^}]*\}", MASK, text)                   # ${prop}
    text = re.sub(r"%[sdf]", MASK, text)                        # printf
    text = re.sub(r"\b[\w.-]+\.(java|xml|md|py|sql|yml|yaml|properties|tf|json|sh)\b",
                  MASK, text)                                   # file names
    text = re.sub(r"\b[a-z]+(?:[A-Z][a-z0-9]*)+\b", MASK, text)  # camelCase
    text = re.sub(r"\b[a-z0-9]+(?:_[a-z0-9]+)+\b", MASK, text)  # snake_case
    text = re.sub(r"\b[A-Za-z]+(?:-[a-z]+){2,}\b", MASK, text)  # env-style-names
    text = re.sub(r"\b[A-Z]{2,}-\d+\b", MASK, text)             # STENT-1234
    text = re.sub(r"\b\d+(\.\d+)+\b", MASK, text)               # 1.55.2
    return text


def split_sentences_with_pos(text):
    """Split into (offset, sentence). Offsets index into `text`.

    Every protection below replaces one character with one character, so the
    protected string and the original stay in step.
    """
    protected = text
    for abbr in ABBREVIATIONS:
        protected = re.sub(r"\b" + re.escape(abbr), abbr.replace(".", "\x00"),
                           protected, flags=re.IGNORECASE)
    protected = re.sub(r"(\d)\.(\d)", "\\1\x00\\2", protected)

    out, pos = [], 0
    for piece in re.split(r"((?<=[.!?])[\"')\]*_]*\s+)", protected):
        if not piece:
            continue
        if re.fullmatch(r"[\"')\]*_]*\s+", piece):
            pos += len(piece)
            continue
        lead = len(piece) - len(piece.lstrip())
        cleaned = piece.replace("\x00", ".").strip()
        if cleaned:
            out.append((pos + lead, cleaned))
        pos += len(piece)
    return out


def split_sentences(text):
    return [t for _, t in split_sentences_with_pos(text)]


def word_count(sentence):
    return len([w for w in re.findall(r"[A-Za-z0-9][\w'-]*", sentence)])


def is_step(sentence, force_step):
    """A step is an instruction, not merely a list item.

    Workspace docs are bullet-heavy and most bullets are descriptive, so the
    marker alone must not impose the 20-word procedural limit. Log messages
    pass force_step, because the rules file gives them the step limit.
    """
    if force_step:
        return True
    first = re.match(r"[A-Za-z]+", sentence)
    return bool(first) and first.group(0).lower() in IMPERATIVE_VERBS


# --------------------------------------------------------------------------
# Sentence-level checks
# --------------------------------------------------------------------------

LABEL = re.compile(r"^\*\*[^*]{1,40}:\*\*\s*")


def check_sentence(raw, line_no, force_step, profile, findings):
    # a leading "**Field:**" is a label, not part of the sentence it introduces
    s = mask_spans(LABEL.sub("", raw))
    low = s.lower()

    limit = 20 if is_step(s, force_step) else 25
    n = word_count(s)
    if n > limit:
        kind = "step" if limit == 20 else "sentence"
        findings.append((line_no, "LEN", f"{n} words in a {kind}; limit is {limit}", raw))

    m = re.search(r"\b(have|has|had)\s+(been\s+)?(\w+ed|%s)\b"
                  % "|".join(IRREGULAR_PARTICIPLES), low)
    if m and not (m.group(2) is None and m.group(3) in ADJECTIVAL_PARTICIPLES):
        findings.append((line_no, "PERFECT", f"'{m.group(0)}'", raw))

    m = re.search(r"\b(am|is|are|was|were|be|been)\s+(\w+ing)\b", low)
    if m and m.group(2) not in (ING_ALLOWED - {"being"}):
        findings.append((line_no, "PROGRESSIVE", f"'{m.group(0)}'", raw))

    m = re.search(r"\b(am|is|are|was|were|be|been|being|get|gets|got)\s+"
                  r"(?:not\s+|only\s+|then\s+|also\s+)?(\w+ed|%s)\b"
                  % "|".join(IRREGULAR_PARTICIPLES), low)
    if m:
        findings.append((line_no, "PASSIVE", f"'{m.group(0)}'", raw))

    words = re.findall(r"[A-Za-z][\w'-]*", s)
    for i, w in enumerate(words):
        # a hyphenated token is judged on its last segment, so an identifier
        # like "atlassian-tooling" is read as "tooling", not as a gerund
        tail = w.lower().rsplit("-", 1)[-1]
        if not tail.endswith("ing") or len(tail) < 5:
            continue
        if tail in ING_ALLOWED:
            continue
        if w[0].isupper() and i > 0:          # technical name, e.g. Smart Trailering
            continue
        findings.append((line_no, "ING", f"'{w}'", raw))
        break

    m = re.search(r"\b(make sure|makes sure|ensure|ensures|verify|verifies|"
                  r"check|checks|confirm|confirms)\s+((?:(?!\bthat\b|\bwhether\b|\bif\b)\w+\s+)"
                  r"{0,5}?)\b(is|are|was|were|has|have|will|can|does|do|did|exists?|"
                  r"contains?|matches|returns?|runs?|fires?)\b", low)
    if m:
        findings.append((line_no, "THAT", f"'{m.group(1)}' introduces a clause "
                                          f"with no 'that'", raw))

    if is_step(s, force_step):
        m = re.search(r"\b(and then|, then|and also)\b", low)
        if m:
            findings.append((line_no, "TWO-ACT", f"'{m.group(1)}'", raw))

    for phrase in SLANG:
        if phrase in low:
            findings.append((line_no, "SLANG", f"'{phrase}'", raw))
            break

    m = re.search(r"\b(?:[a-z]{3,}\s+){3}[a-z]{3,}\b", s)
    if m and not re.search(r"\b(the|a|an|of|to|in|on|for|and|or|is|are|that|"
                           r"with|from|by|as|at|it|be|not|when|while|where|"
                           r"which|who|than|then|so|but|if|after|before|into|"
                           r"onto|over|under|per|via|until|unless|because|"
                           r"since|though|only|also|any|all|each|its|their|"
                           r"this|these|those|has|have|was|were|will|can|"
                           r"does|do|did|no|nor|out|off|up|down|new|same)\b",
                           m.group(0)):
        findings.append((line_no, "NOUNS", f"'{m.group(0).strip()}'", raw))

    if profile != "customer":
        m = re.search(r"\b\w+n't\b|\b\w+'(?:ll|re|ve|d|m)\b|"
                      r"\b(?:it|that|what|there|here|let|who|he|she)'s\b",
                      raw, re.IGNORECASE)
        if m:
            findings.append((line_no, "CONTRACTION", f"'{m.group(0)}'", raw))


# --------------------------------------------------------------------------
# Prose mode
# --------------------------------------------------------------------------

def check_prose(text, profile, term_pairs, touched=None):
    """Check prose unit by unit, where a unit is a paragraph or one list item.

    Markdown here is hard-wrapped, so a sentence routinely spans several lines.
    Each unit is joined back into one string before it is split into sentences;
    a per-line split would measure fragments and double-count sentences. Each
    finding is then mapped back to the line its sentence starts on.

    `touched` is the set of lines a diff adds. A unit is checked when any of
    its lines is in that set, so an edit inside a wrapped paragraph is caught.
    A per-finding line filter would miss it, because the finding often lands
    on the paragraph's first line, which the diff never touched.
    """
    findings = []
    lines = text.split("\n")

    in_fence = False
    # a lone "---" on line 1 is frontmatter only when a second one closes it
    in_frontmatter = bool(
        lines and lines[0].strip() == "---"
        and any(l.strip() == "---" for l in lines[1:]))

    unit, unit_is_list = [], False        # unit: list of (line_no, body)

    def flush():
        nonlocal unit, unit_is_list
        if not unit:
            return
        unit_lines = [n for n, _ in unit]
        if touched is not None and not any(n in touched for n in unit_lines):
            unit, unit_is_list = [], False
            return

        bodies = [b for _, b in unit]
        joined = " ".join(bodies).strip()
        if joined:
            # offset of each body inside `joined`, to map a sentence to a line
            starts, at = [], 0
            for n, b in unit:
                starts.append((at, n))
                at += len(b) + 1

            def line_at(offset):
                found = unit[0][0]
                for begin, n in starts:
                    if begin <= offset:
                        found = n
                    else:
                        break
                return found

            sentences = split_sentences_with_pos(joined)
            for offset, sentence in sentences:
                check_sentence(sentence, line_at(offset), False,
                               profile, findings)
            if not unit_is_list and len(sentences) > 6:
                findings.append((unit[0][0], "PARA",
                                 f"{len(sentences)} sentences; limit is 6",
                                 joined[:90]))
        unit, unit_is_list = [], False

    for i, line in enumerate(lines, start=1):
        stripped = line.strip()

        if in_frontmatter:
            if i > 1 and stripped == "---":
                in_frontmatter = False
            continue
        if stripped.startswith("```") or stripped.startswith("~~~"):
            flush()
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        if not stripped:
            flush()
            continue
        if stripped.startswith("#") or stripped.startswith("|") or \
           stripped.startswith("<") or re.match(r"^[-*_]{3,}$", stripped):
            flush()
            continue

        marker = re.match(r"^\s*(?:[-*+]\s+|\d+[.)]\s+)", line)
        body = re.sub(r"^\s*(?:[-*+]\s+|\d+[.)]\s+)", "", line)
        body = re.sub(r"^\s*>\s?", "", body).strip()

        if marker:
            flush()
            unit_is_list = True
            unit = [(i, body)]
        else:
            unit.append((i, body))

    flush()
    if touched is None:
        findings.extend(check_terms(text, term_pairs))
    return findings


def strip_non_prose(text):
    """Drop YAML frontmatter and fenced code blocks."""
    lines, out, in_fence = text.split("\n"), [], False
    if lines and lines[0].strip() == "---" and \
       any(l.strip() == "---" for l in lines[1:]):
        for i in range(1, len(lines)):
            if lines[i].strip() == "---":
                lines = lines[i + 1:]
                break
    for line in lines:
        st = line.strip()
        if st.startswith("```") or st.startswith("~~~"):
            in_fence = not in_fence
            continue
        if not in_fence:
            out.append(line)
    return "\n".join(out)


def check_terms(text, term_pairs):
    body = mask_spans(strip_non_prose(text)).lower()
    out = []
    for a, b in term_pairs:
        if re.search(r"\b%s\b" % re.escape(a), body) and \
           re.search(r"\b%s\b" % re.escape(b), body):
            out.append((0, "TERMS", f"both '{a}' and '{b}' appear; pick one", ""))
    return out


# --------------------------------------------------------------------------
# Java mode: log messages and code comments
# --------------------------------------------------------------------------

def lex_java(src):
    """Return (line_comments, block_comments, code).

    `code` keeps one newline for every newline in the source, including the
    ones inside comments and string literals, so a match offset in it still
    maps back to the real line number.
    """
    line_comments, block_comments = [], []
    out = []
    i, n, line = 0, len(src), 1

    while i < n:
        c = src[i]
        nxt = src[i + 1] if i + 1 < n else ""
        if c == "\n":
            line += 1
            out.append(c)
            i += 1
        elif src.startswith('"""', i):                      # Java text block
            j = src.find('"""', i + 3)
            j = n if j == -1 else j + 3
            chunk = src[i:j]
            out.append(chunk)
            line += chunk.count("\n")
            i = j
        elif c == '"' or c == "'":
            quote = c
            j = i + 1
            while j < n and src[j] != quote:
                if src[j] == "\\":
                    j += 1
                j += 1
            chunk = src[i:min(j + 1, n)]
            out.append(chunk)
            line += chunk.count("\n")
            i = j + 1
        elif c == "/" and nxt == "/":
            j = src.find("\n", i)
            j = n if j == -1 else j
            line_comments.append((line, src[i + 2:j].strip()))
            i = j                                            # the \n is next
        elif c == "/" and nxt == "*":
            j = src.find("*/", i + 2)
            j = n if j == -1 else j + 2
            chunk = src[i:j]
            block_comments.append((line, chunk))
            out.append("\n" * chunk.count("\n"))             # keep the offsets
            line += chunk.count("\n")
            i = j
        else:
            out.append(c)
            i += 1
    return line_comments, block_comments, "".join(out)


LOG_CALL = re.compile(
    r"\b(?:log|LOG|logger|LOGGER)\s*\.\s*(?:trace|debug|info|warn|error)\s*\(\s*"
    r'"((?:[^"\\]|\\.)*)"')


def check_java(src, profile, term_pairs):
    findings = []
    line_comments, block_comments, code = lex_java(src)

    for line_no, body in line_comments:
        if not body or not re.search(r"[A-Za-z]{3}", body):
            continue
        for s in split_sentences(body):
            check_sentence(s, line_no, False, profile, findings)

    for line_no, body in block_comments:
        findings.append((line_no, "BLOCK", "block comment", body.split("\n")[0][:70]))

    for m in LOG_CALL.finditer(code):
        line_no = code[:m.start()].count("\n") + 1
        msg = m.group(1)
        if not re.search(r"[A-Za-z]{3}", msg):
            continue
        for s in split_sentences(msg):
            check_sentence(s, line_no, True, profile, findings)

    return findings


def lex_python(src):
    """Return (line_comments, code) for Python; docstrings are code here."""
    comments, out = [], []
    i, n, line = 0, len(src), 1
    while i < n:
        c = src[i]
        if c == "\n":
            line += 1
            out.append(c)
            i += 1
        elif src.startswith('"""', i) or src.startswith("'''", i):
            q = src[i:i + 3]
            j = src.find(q, i + 3)
            j = n if j == -1 else j + 3
            chunk = src[i:j]
            out.append(chunk)
            line += chunk.count("\n")
            i = j
        elif c in "\"'":
            j = i + 1
            while j < n and src[j] != c and src[j] != "\n":
                if src[j] == "\\":
                    j += 1
                j += 1
            chunk = src[i:min(j + 1, n)]
            out.append(chunk)
            line += chunk.count("\n")
            i = j + 1
        elif c == "#":
            j = src.find("\n", i)
            j = n if j == -1 else j
            if not (line == 1 and src.startswith("#!")):
                comments.append((line, src[i + 1:j].strip()))
            i = j
        else:
            out.append(c)
            i += 1
    return comments, "".join(out)


LICENSE_HINT = re.compile(r"copyright|license|licence|SPDX", re.I)


def full_line_comments(src, comments, marker):
    """Line numbers whose comment starts the line (no code before it)."""
    lines = src.split("\n")
    full = set()
    for line_no, _ in comments:
        text = lines[line_no - 1] if 0 < line_no <= len(lines) else ""
        if text.lstrip().startswith(marker):
            full.add(line_no)
    return full


def check_comments(line_comments, full_lines, profile, findings):
    """Comment rules: one sentence per comment, no runs of comment lines, ASD-STE100 per sentence."""
    prev = None
    for line_no, body in line_comments:
        if line_no in full_lines and prev is not None and prev == line_no - 1:
            findings.append((line_no, "COMMENT-RUN", "comment continues the line above", body[:70]))
        prev = line_no if line_no in full_lines else None
        if not body or not re.search(r"[A-Za-z]{3}", body):
            continue
        sentences = split_sentences(body)
        if len(sentences) > 1:
            findings.append((line_no, "ONE-SENT", f"{len(sentences)} sentences", body[:70]))
        for s in sentences:
            check_sentence(s, line_no, False, profile, findings)


def check_cpp(src, profile, term_pairs):
    findings = []
    line_comments, block_comments, _ = lex_java(src)
    check_comments(line_comments, full_line_comments(src, line_comments, "//"), profile, findings)
    for line_no, body in block_comments:
        if LICENSE_HINT.search(body):
            continue  # license headers stay as they are
        findings.append((line_no, "BLOCK", "block comment", body.split("\n")[0][:70]))
    return findings


def check_python(src, profile, term_pairs):
    findings = []
    comments, _ = lex_python(src)
    check_comments(comments, full_line_comments(src, comments, "#"), profile, findings)
    return findings


CODE_CHECKERS = {"java": None, "cpp": check_cpp, "python": check_python}


def check_code(mode, text, profile, term_pairs):
    if mode == "java":
        return check_java(text, profile, term_pairs)
    return CODE_CHECKERS[mode](text, profile, term_pairs)


def checkable(path):
    """(mode, profile) for a path, or None; CMake files are code with # comments."""
    base = os.path.basename(path)
    if base == "CMakeLists.txt" or base.endswith(".cmake"):
        return ("python", "code")
    return CHECKABLE.get(os.path.splitext(path)[1].lower())


def mode_for(path):
    return (checkable(path) or ("prose", "prose"))[0]


NON_ENGLISH = re.compile(r"[ąčęėįšųūžĄČĘĖĮŠŲŪŽ]")


def is_non_english(text):
    """Text in another language is not English, so the English rules do not apply."""
    return len(NON_ENGLISH.findall(text)) > 20


# --------------------------------------------------------------------------
# Staged mode (pre-commit hook)
# --------------------------------------------------------------------------

CHECKABLE = {".java": ("java", "code"), ".md": ("prose", "prose"),
             ".txt": ("prose", "prose"),
             ".c": ("cpp", "code"), ".cc": ("cpp", "code"), ".cpp": ("cpp", "code"),
             ".cxx": ("cpp", "code"), ".h": ("cpp", "code"), ".hh": ("cpp", "code"),
             ".hpp": ("cpp", "code"), ".py": ("python", "code")}

# These files quote the violations they forbid, so the gate would block any
# edit to a bad example. The rules file already says not to check them.
EXCLUDED = (".claude/rules/", ".claude/skills/", ".claude/commands/",
            ".claude/agents/", "ste100-check.py", "ste100_check.py",
            # the checker's own word lists are data, not prose
            "ste100-allow-ing.txt", "ste100-terms.tsv")

# The rules govern text a person writes; captured tool output is quoted evidence and stays verbatim.
# The sentinel is deliberately not an English phrase: a page ABOUT generated files would carry one,
# and would then be exempt by accident. A capture script writes this line into the file it records.
GENERATED_MARKER = "ste100-check: generated"


def is_generated(text):
    """True when a header line IS the marker, not merely mentions it.

    Prose that discusses the marker, such as this change's own commit message,
    must stay checked, so a substring match anywhere is not enough.
    """
    for line in text.split("\n")[:10]:
        stripped = line.strip()
        for prefix in ("#", "//", "--", ";", "<!--", "*"):
            if stripped.startswith(prefix):
                stripped = stripped[len(prefix):].strip()
                break
        if stripped.rstrip("-->").strip() == GENERATED_MARKER:
            return True
    return False


def git_out(args, cwd=None):
    import subprocess
    r = subprocess.run(["git", "-c", "core.quotePath=false"] + args,
                       cwd=cwd, capture_output=True, text=True)
    return r.stdout if r.returncode == 0 else ""


def added_lines(path, root):
    """Line numbers this staged diff adds to `path`."""
    out = git_out(["diff", "--cached", "-U0", "--", path], cwd=root)
    hit = set()
    for m in re.finditer(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@", out, re.M):
        start = int(m.group(1))
        count = 1 if m.group(2) is None else int(m.group(2))
        hit.update(range(start, start + count))
    return hit


def check_staged(profile_override, term_pairs):
    """Check staged files, reporting only what the diff touches.

    A whole-file run is not usable here: the existing sources carry hundreds
    of pre-existing findings, so a hook that reported them would block every
    commit and be turned off the same day.
    """
    root = git_out(["rev-parse", "--show-toplevel"]).strip()
    if not root:
        return [], True
    names = [f for f in git_out(
        ["diff", "--cached", "--name-only", "--diff-filter=ACM"],
        cwd=root).split("\n") if f.strip()]

    findings = []
    for name in names:
        if any(part in name for part in EXCLUDED):
            continue
        kind = checkable(name)
        if kind is None:
            continue
        mode, default_profile = kind
        text = git_out(["show", f":{name}"], cwd=root)
        if not text or (mode == "prose" and is_non_english(text)):
            continue
        if is_generated(text):
            print(f"{name}: skipped, the file declares itself generated", file=sys.stderr)
            continue
        profile = profile_override or default_profile
        touched = added_lines(name, root)
        if mode != "prose":
            found = [f for f in check_code(mode, text, profile, term_pairs)
                     if f[0] and f[0] in touched]
        else:
            found = check_prose(text, profile, term_pairs, touched=touched)
        for line_no, rule, detail, excerpt in found:
            findings.append((name, line_no, rule, detail, excerpt))
    return findings, False


def check_diff(base, profile_override, term_pairs):
    """Like check_staged, for the lines added between BASE and the working tree."""
    root = git_out(["rev-parse", "--show-toplevel"]).strip()
    if not root:
        return [], True
    names = [f for f in git_out(["diff", "--name-only", "--diff-filter=ACM", base],
                                cwd=root).split("\n") if f.strip()]
    findings = []
    for name in names:
        if any(part in name for part in EXCLUDED):
            continue
        kind = checkable(name)
        if kind is None:
            continue
        mode, default_profile = kind
        path = os.path.join(root, name)
        if not os.path.exists(path):
            continue
        with open(path, encoding="utf-8", errors="replace") as fh:
            text = fh.read()
        if is_generated(text) or (mode == "prose" and is_non_english(text)):
            continue
        out = git_out(["diff", "-U0", base, "--", name], cwd=root)
        touched = set()
        for m in re.finditer(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@", out, re.M):
            start = int(m.group(1))
            count = 1 if m.group(2) is None else int(m.group(2))
            touched.update(range(start, start + count))
        profile = profile_override or default_profile
        if mode != "prose":
            found = [f for f in check_code(mode, text, profile, term_pairs) if f[0] in touched]
        else:
            found = check_prose(text, profile, term_pairs, touched=touched)
        for line_no, rule, detail, excerpt in found:
            findings.append((name, line_no, rule, detail, excerpt))
    return findings, False


def read_commit_msg(path):
    """Strip a commit message down to the prose a person wrote.

    Git comment lines, the `commit -v` diff below the scissors, and the
    machine-written messages (merge, revert, fixup, squash) are not the
    author's prose, so none of them are checked.
    """
    with open(path, encoding="utf-8", errors="replace") as fh:
        raw = fh.read()

    cut = re.search(r"^# -+ >8 -+$", raw, re.M)
    if cut:
        raw = raw[:cut.start()]

    kept = [l for l in raw.split("\n") if not l.startswith("#")]
    text = "\n".join(kept).strip()

    if re.match(r"^(Merge |Revert |fixup!|squash!|amend!)", text):
        return ""
    return text


# --------------------------------------------------------------------------
# Driver
# --------------------------------------------------------------------------

def load_allow_ing():
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                        "ste100-allow-ing.txt")
    if not os.path.exists(path):
        return
    with open(path, encoding="utf-8") as fh:
        for raw in fh:
            raw = raw.strip().lower()
            if raw and not raw.startswith("#"):
                ING_ALLOWED.add(raw)


def load_term_pairs(path):
    pairs = list(DEFAULT_TERM_PAIRS)
    if path and os.path.exists(path):
        with open(path, encoding="utf-8") as fh:
            for raw in fh:
                raw = raw.strip()
                if not raw or raw.startswith("#"):
                    continue
                bits = raw.split("\t")
                if len(bits) >= 2:
                    pairs.append((bits[0].strip().lower(), bits[1].strip().lower()))
    seen, unique = set(), []
    for a, b in pairs:
        if (a, b) not in seen:
            seen.add((a, b))
            unique.append((a, b))
    return unique


def main():
    ap = argparse.ArgumentParser(
        description="Check text against the adopted ASD-STE100 writing rules.")
    ap.add_argument("files", nargs="*", help="files to check, or - for stdin")
    ap.add_argument("--mode", choices=["auto", "prose", "java", "cpp", "python"], default="auto")
    ap.add_argument("--profile", choices=["prose", "customer", "code"], default="prose",
                    help="customer allows contractions (customer-response carve-out)")
    ap.add_argument("--strict", action="store_true", help="treat warnings as errors")
    ap.add_argument("--warn-only", action="store_true", help="always exit 0")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--terms-file", default=None,
                    help="TSV of preferred<TAB>avoided term pairs")
    ap.add_argument("--staged", action="store_true",
                    help="check staged files, only on the lines the diff adds "
                         "(for a pre-commit hook)")
    ap.add_argument("--diff", metavar="REV",
                    help="check the lines added since REV in the working tree")
    ap.add_argument("--commit-msg", metavar="FILE",
                    help="check a commit message file (for a commit-msg hook)")
    ap.add_argument("--list-rules", action="store_true")
    args = ap.parse_args()

    if args.list_rules:
        for rule, (sev, desc) in RULES.items():
            print(f"{rule:<12} {sev:<6} {desc}")
        return 0

    if not args.files and not args.staged and not args.commit_msg and not args.diff:
        ap.error("no files given")

    load_allow_ing()
    if args.terms_file and not os.path.exists(args.terms_file):
        print(f"--terms-file not found: {args.terms_file}", file=sys.stderr)
        return 2
    default_terms = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                 "ste100-terms.tsv")
    term_pairs = load_term_pairs(args.terms_file or default_terms)

    all_findings, counts = [], {"error": 0, "warn": 0}

    if args.commit_msg:
        text = read_commit_msg(args.commit_msg)
        if not text:
            return 0
        for line_no, rule, detail, excerpt in sorted(
                check_prose(text, args.profile, term_pairs)):
            sev = "error" if args.strict else RULES[rule][0]
            counts[sev] += 1
            print(f"commit message:{line_no}: {sev} {rule} - {detail}")
            if excerpt.strip():
                print(f"    {excerpt.strip()[:110]}")
        if counts["error"] or counts["warn"]:
            print(f"\n{counts['error']} error(s), {counts['warn']} warning(s) "
                  f"in the commit message - ASD-STE100 writing rules")
        if counts["error"] and not args.warn_only:
            print("Commit blocked. Reword the message, or bypass once with "
                  "'git commit --no-verify'.")
            return 1
        return 0

    if args.staged or args.diff:
        override = args.profile if args.profile != "prose" else None
        if args.diff:
            staged, no_repo = check_diff(args.diff, override, term_pairs)
        else:
            staged, no_repo = check_staged(override, term_pairs)
        if no_repo:
            return 0
        for name, line_no, rule, detail, excerpt in sorted(staged):
            sev = "error" if args.strict else RULES[rule][0]
            counts[sev] += 1
            print(f"{name}:{line_no}: {sev} {rule} - {detail}")
            if excerpt.strip():
                print(f"    {excerpt.strip()[:110]}")
        if counts["error"] or counts["warn"]:
            print(f"\n{counts['error']} error(s), {counts['warn']} warning(s) "
                  f"on added lines - ASD-STE100 writing rules")
        if counts["error"] and not args.warn_only:
            print("Commit blocked. Fix the errors, or bypass once with "
                  "'git commit --no-verify'.")
            return 1
        return 0

    for path in args.files:
        if path == "-":
            text, label, mode = sys.stdin.read(), "<stdin>", "prose"
        else:
            if not os.path.exists(path):
                print(f"{path}: no such file", file=sys.stderr)
                counts["error"] += 1
                continue
            with open(path, encoding="utf-8", errors="replace") as fh:
                text = fh.read()
            if is_generated(text):
                print(f"{path}: skipped, the file declares itself generated", file=sys.stderr)
                continue
            if any(part in path for part in EXCLUDED):
                print(f"{path}: skipped, this file quotes the violations it forbids", file=sys.stderr)
                continue
            label = path
            mode = args.mode
            if mode == "auto":
                mode = mode_for(path)

        profile = "code" if mode != "prose" and args.profile == "prose" else args.profile
        found = check_code(mode, text, profile, term_pairs) if mode != "prose" \
            else check_prose(text, profile, term_pairs)

        for line_no, rule, detail, excerpt in sorted(found, key=lambda f: (f[0], f[1])):
            sev = RULES[rule][0]
            if args.strict:
                sev = "error"
            counts[sev] += 1
            all_findings.append({"file": label, "line": line_no, "rule": rule,
                                 "severity": sev, "detail": detail,
                                 "excerpt": excerpt.strip()[:110]})

    if args.json:
        print(json.dumps({"findings": all_findings, "counts": counts}, indent=2))
    else:
        current = None
        for f in all_findings:
            if f["file"] != current:
                current = f["file"]
                print(f"\n{current}")
            loc = f"{f['line']}" if f["line"] else "-"
            print(f"  {loc:>5}  {f['severity']:<5} {f['rule']:<12} {f['detail']}")
            if f["excerpt"]:
                print(f"         {f['excerpt']}")
        print(f"\n{counts['error']} error(s), {counts['warn']} warning(s)")
        if counts["error"] or counts["warn"]:
            print("Writing rules only - this says nothing about the approved-word "
                  "dictionary, which is not vendored here.")

    if args.warn_only:
        return 0
    return 1 if counts["error"] else 0


if __name__ == "__main__":
    sys.exit(main())
