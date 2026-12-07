"""Read-only style scanning and protected-content comparison."""

import argparse
from bisect import bisect_right
from collections import defaultdict
from dataclasses import dataclass
from difflib import SequenceMatcher
import json
import os
from pathlib import Path
import re
import stat
import sys


EXTENSIONS = {".md", ".tex", ".txt"}
SKIP_DIRS = {"build", "dist", "node_modules", "__pycache__"}
MATH_ENVS = (
    "math", "displaymath", "equation", "align", "alignat", "flalign",
    "gather", "multline", "eqnarray", "dmath",
)
CODE_ENVS = ("verbatim", "Verbatim", "lstlisting", "minted", "comment")
TEX_REFERENCE = re.compile(
    r"\\(?:label|(?:page|auto|eq|name|[cC])ref|ref|[cC]pageref|"
    r"(?:[a-zA-Z]*[cC]ite[a-zA-Z]*|nocite)|bibliography|addbibresource|"
    r"includegraphics|input|include|subfile|hyperref|href|url|nolinkurl|"
    r"lstinputlisting|SI|qty|num|unit|footnotemark)(?![a-zA-Z])\*?"
)
TEX_START = re.compile(
    r"[%$]|\\(?:[([]|verb\*?(?![a-zA-Z])|begin\s*\{[a-zA-Z]+\*?\})"
    r"|" + TEX_REFERENCE.pattern
)
TEX_ENV = re.compile(r"\\begin\s*\{([a-zA-Z]+\*?)\}")
TEX_ARG_GAP = re.compile(r"(?:\s|%[^\n]*(?:\n|$))*")
GROUP_MARKS = re.compile(r"[%{}\[\]()]")
MD_BLOCK = re.compile(r"(?m)^[ \t]{0,3}([~]{3,}|[\x60]{3,})[^\n]*")
MD_INLINE = re.compile(r"[\x60$]|\]\(|\[(?=-?@)|\\[([]")
NUMBER = re.compile(
    r"(?<![0-9.])[+\-\u2212]?(?:[0-9]+(?:\.[0-9]+)?|\.[0-9]+)"
    r"(?:[eE][+\-]?[0-9]+)?"
    r"(?:[ \t]*(?:°[CF]|[%％]|(?:GHz|MHz|kHz|Hz|dB(?:A|C)?|"
    r"mV|kV|V|kPa|MPa|Pa|µm|μm|mm|cm|km|m/s|N[ \t]*[·⋅][ \t]*m|N|kg|ms|m|s|"
    r"rpm|K|J|W)(?![a-zA-Z0-9])))?"
)
UNIT_DOT = re.compile(r"(?<![A-Za-z])N[ \t]*[·⋅][ \t]*m(?![A-Za-z])")
STYLE = [
    ("contrast", r"(?:不是|并非|不只(?:是)?|不仅(?:是)?)[^。！？!?；;\n]{1,70}?(?:而是|而在于|更是)"),
    ("negated-claim", r"不等于|并不宣称"),
    ("defensive-parenthesis", r"[（(][^()（）\n]{0,28}(?:并非|不是|并不|不代表|不等于|仅供|无意宣称)[^()（）\n]{0,80}[）)]"),
    ("scope", r"仅适用于|只适用于"),
    ("decorative-dot", r"(?<=[\u3400-\u9fff])[ \t]*·[ \t]*(?=[\u3400-\u9fffA-Za-z0-9])|(?<=[^ \t\n])[ \t]+·[ \t]+(?=[^ \t\n])"),
    ("extra-note", r"^(?:\s*[>#*_-]\s*)*(?:说明|备注|温馨提示|补充说明)[* \t]*[：:]|<small\b[^>\n]*>|\\subtitle(?![a-zA-Z])"),
    ("cliche", r"一次性对清楚|口径来自"),
    ("repeated-question", r"能不能[^。！!；;\n]{0,80}?能不能"),
]
STYLE = [(rule, re.compile(pattern, re.MULTILINE)) for rule, pattern in STYLE]


@dataclass(frozen=True)
class Span:
    kind: str
    start: int
    end: int


def escaped(text, index):
    start = index
    while start and text[start - 1] == "\\":
        start -= 1
    return (index - start) % 2 == 1


def line_end(text, start):
    end = text.find("\n", start)
    return len(text) if end < 0 else end


def blank(text, spans):
    """Mask syntax without moving any source offsets."""
    chars = list(text)
    for span in spans:
        for i in range(span.start, span.end):
            if chars[i] != "\n":
                chars[i] = " "
    return "".join(chars)


def unclosed(text, start, what):
    return ValueError(f"line {text.count(chr(10), 0, start) + 1}: unclosed {what}")


def group_end(text, start, *, comments=False):
    pairs = {"{": "}", "[": "]", "(": ")"}
    stack = [pairs[text[start]]]
    comment_end = 0
    for match in GROUP_MARKS.finditer(text, start + 1):
        i = match.start()
        if i < comment_end:
            continue
        if escaped(text, i):
            continue
        char = match[0]
        if comments and char == "%":
            comment_end = line_end(text, i)
            continue
        if char == stack[-1]:
            stack.pop()
            if not stack:
                return i + 1
        elif char in pairs and (char == text[start] or char == "{"):
            stack.append(pairs[char])
    raise unclosed(text, start, text[start] + pairs[text[start]])


def tex_end(text, start, delimiter, opener, comments=True):
    pattern = re.compile(delimiter + (r"|%[^\n]*" if comments else ""))
    pos = start
    while match := pattern.search(text, pos):
        pos = match.start() + 1
        if escaped(text, match.start()):
            continue
        if comments and match[0].startswith("%"):
            pos = match.end()
            continue
        return match.end()
    raise unclosed(text, opener, "math or verbatim block")


def tex_spans(text):
    pos = 0
    while match := TEX_START.search(text, pos):
        start, pos = match.span()
        token = match[0]
        if escaped(text, start):
            continue
        if token == "%":
            pos = line_end(text, pos)
            yield Span("ignored", start, pos)
        elif token == "$":
            double = text.startswith("$$", start)
            pos = tex_end(text, start + (2 if double else 1),
                          r"\$\$" if double else r"\$", start)
            yield Span("math", start, pos)
        elif token in (r"\(", r"\["):
            pos = tex_end(text, pos, re.escape({r"\(": r"\)", r"\[": r"\]"}[token]), start)
            yield Span("math", start, pos)
        elif env := TEX_ENV.fullmatch(token):
            name = env[1]
            base = name.rstrip("*")
            if base in MATH_ENVS or base in CODE_ENVS:
                code = base in CODE_ENVS
                pos = tex_end(text, pos, r"\\end\s*\{" + re.escape(name) + r"\}",
                              start, comments=not code)
                yield Span("code" if code else "math", start, pos)
        elif token in (r"\verb", r"\verb*"):
            if pos < len(text) and not text[pos].isspace():
                end = text.find(text[pos], pos + 1, line_end(text, pos))
                if end < 0:
                    raise unclosed(text, start, token)
                pos = end + 1
                yield Span("code", start, pos)
        else:
            # Keep optional arguments and the first required group, not a link's display text.
            command = token.rstrip("*")
            fields = 2 if command in (r"\SI", r"\qty") else 1
            end = pos
            while fields:
                arg = TEX_ARG_GAP.match(text, end).end()
                if arg == len(text) or text[arg] not in "[{":
                    break
                url = text[arg] == "{" and command in (r"\href", r"\url", r"\nolinkurl")
                end = group_end(text, arg, comments=not url)
                if text[arg] == "{":
                    fields -= 1
            if end > pos:
                pos = end
                yield Span("latex-reference", start, pos)


def markdown_spans(text):
    blocks = []
    if re.match(r"\A---[ \t]*\n", text):
        end = re.search(r"(?m)^(?:---|\.\.\.)[ \t]*$", text.split("\n", 1)[1])
        if end:
            blocks.append(Span("metadata", 0, text.index("\n") + 1 + end.end()))
    pos = blocks[-1].end if blocks else 0
    while fence := MD_BLOCK.search(text, pos):
        marker = fence[1]
        end = re.compile(r"(?m)^[ \t]{0,3}" + re.escape(marker[0])
                         + "{" + str(len(marker)) + r",}[ \t]*$").search(text, fence.end())
        if not end:
            raise unclosed(text, fence.start(), "Markdown code fence")
        pos = end.end()
        blocks.append(Span("code", fence.start(), pos))

    masked = blank(text, blocks)
    # Quoted material and reference definitions are not editable prose.
    for line in re.finditer(r"(?m)^[ \t]{0,3}(?:>[^\n]*|\[(?!\^)[^\]\n]+\]:[ \t]*\S[^\n]*)", masked):
        kind = "quote" if line[0].lstrip().startswith(">") else "link"
        blocks.append(Span(kind, *line.span()))
    masked = blank(text, blocks)
    yield from blocks
    pos = 0
    while match := MD_INLINE.search(masked, pos):
        start, pos = match.span()
        token = match[0]
        if escaped(masked, start):
            continue
        if token == "\x60":
            ticks = re.match(r"\x60+", masked[start:])[0]
            pos = start + len(ticks)
            closer = re.compile(r"(?<!\x60)" + re.escape(ticks) + r"(?!\x60)").search(masked, pos)
            if closer:
                pos = closer.end()
                yield Span("code", start, pos)
        elif token == "](":
            pos = group_end(masked, start + 1)
            yield Span("link", start + 1, pos)
        elif token == "[":
            pos = group_end(masked, start)
            yield Span("markdown-citation", start, pos)
        elif token in (r"\(", r"\[") or masked.startswith("$$", start):
            delimiter = {r"\(": r"\)", r"\[": r"\]"}.get(token, "$$")
            pos = tex_end(masked, start + 2, re.escape(delimiter), start, comments=False)
            yield Span("math", start, pos)
        elif token == "$" and pos < len(masked) and not masked[pos].isspace():
            # A lone dollar before an amount is common in Markdown; single-dollar math is inline.
            end = re.search(r"(?<!\\)(?<=\S)\$(?![\d$])", masked[pos:line_end(masked, pos)])
            if end:
                pos += end.end()
                yield Span("math", start, pos)


def protected(text, suffix):
    if suffix == ".tex":
        spans = list(tex_spans(text))
    elif suffix == ".md":
        spans = list(markdown_spans(text))
    else:
        spans = []
    return spans, blank(text, spans)


def scan(text, suffix):
    spans, prose = protected(text, suffix)
    prose = blank(prose, [Span("ignored", *m.span()) for m in UNIT_DOT.finditer(prose)])
    lines = [0, *(m.end() for m in re.finditer("\n", text))]
    findings = []
    for rule, pattern in STYLE:
        matches = list(pattern.finditer(prose))
        if rule == "extra-note":
            # A blockquote is normally protected, but its explicit note label is useful to flag.
            matches.extend(m for span in spans if span.kind == "quote"
                           for m in [pattern.match(text, span.start, span.end)] if m)
        for match in matches:
            start = match.start() + len(match[0]) - len(match[0].lstrip())
            line = bisect_right(lines, start)
            findings.append({
                "rule": rule,
                "line": line,
                "column": start - lines[line - 1] + 1,
                "text": text[start:match.end()].strip(),
            })
    return sorted(findings, key=lambda m: (m["line"], m["column"], m["rule"]))


def inventory(text, suffix):
    spans, prose = protected(text, suffix)
    spans += [Span("number", *m.span()) for m in NUMBER.finditer(prose)]
    entries = defaultdict(list)
    lines = [0, *(m.end() for m in re.finditer("\n", text))]
    for span in sorted(spans, key=lambda s: s.start):
        if span.kind == "ignored":
            continue
        fragment = text[span.start:span.end]
        if span.kind == "number":
            # Unit spacing is typography; the value and unit are not.
            fragment = re.sub(r"[ \t]+", "", fragment)
        entries[span.kind].append({
            "line": bisect_right(lines, span.start),
            "text": fragment,
        })
    return entries


def verify(before, after, suffix):
    left, right = inventory(before, suffix), inventory(after, suffix)
    changes = []
    for kind in sorted(left.keys() | right.keys()):
        old, new = left[kind], right[kind]
        diff = SequenceMatcher(None, [v["text"] for v in old],
                               [v["text"] for v in new], autojunk=False)
        for op, lo, hi, new_lo, new_hi in diff.get_opcodes():
            if op != "equal":
                changes.append({"kind": kind, "operation": op,
                                "before": old[lo:hi], "after": new[new_lo:new_hi]})
    return changes


def scan_paths(root):
    if root.is_file():
        return [root]
    if not root.is_dir():
        raise ValueError(f"not a file or directory: {root}")
    paths = []
    for folder, dirs, files in os.walk(root):
        for name in list(dirs):
            path = Path(folder) / name
            info = path.lstat()
            if (name.startswith(".") or name in SKIP_DIRS or path.is_symlink()
                    or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
                dirs.remove(name)
        paths.extend(Path(folder) / name for name in files if not name.startswith(".")
                     and Path(name).suffix.lower() in EXTENSIONS
                     and not (Path(folder) / name).is_symlink())
    if not paths:
        raise ValueError(f"no supported documents under: {root}")
    return sorted(paths)


def read(path):
    if path.suffix.lower() not in EXTENSIONS:
        raise ValueError(f"unsupported extension: {path}")
    return path.read_text(encoding="utf-8-sig")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    scan_args = commands.add_parser("scan", help="list style candidates without editing")
    scan_args.add_argument("path", type=Path)
    verify_args = commands.add_parser("verify", help="compare protected content")
    verify_args.add_argument("before", type=Path)
    verify_args.add_argument("after", type=Path)
    for command in (scan_args, verify_args):
        command.add_argument("--json", action="store_true")
    args = parser.parse_args()
    try:
        if args.command == "scan":
            paths = scan_paths(args.path)
            findings = []
            for path in paths:
                try:
                    findings.extend({"path": str(path), **item}
                                    for item in scan(read(path), path.suffix.lower()))
                except ValueError as error:
                    raise ValueError(f"{path}: {error}") from error
            if args.json:
                print(json.dumps({"files_scanned": len(paths), "findings": findings}, ensure_ascii=False))
            else:
                for item in findings:
                    print("{path}:{line}:{column} [{rule}] {text}".format(**item))
                print(f"{len(paths)} file(s), {len(findings)} candidate(s).")
            return 0
        if args.before.suffix.lower() != args.after.suffix.lower():
            raise ValueError("before and after must use the same format")
        changes = verify(read(args.before), read(args.after), args.before.suffix.lower())
    except (OSError, ValueError) as error:
        print(error, file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps({"unchanged": not changes, "changes": changes}, ensure_ascii=False))
    else:
        for change in changes:
            print(f"{change['kind']} ({change['operation']})")
            for key in ("before", "after"):
                for entry in change[key]:
                    print(f"  {key}:{entry['line']}: {entry['text']!r}")
        print("Protected content changed." if changes else "No protected changes detected.")
    return int(bool(changes))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    sys.exit(main())
