import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "plainwriting.py"


class PlainwritingCLITests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def write(self, name, content):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content.encode("utf-8"))
        return path

    def snapshot(self):
        return {
            path.relative_to(self.root): (path.read_bytes(), path.stat().st_mtime_ns)
            for path in self.root.rglob("*")
            if path.is_file()
        }

    def run_cli(self, *args, expected=0):
        before = self.snapshot()
        result = subprocess.run(
            [sys.executable, str(SCRIPT), *map(str, args)],
            cwd=self.root,
            env={**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONDONTWRITEBYTECODE": "1"},
            capture_output=True,
            timeout=15,
            check=False,
        )
        self.assertEqual(self.snapshot(), before, "CLI modified the input tree")
        self.assertEqual(
            result.returncode,
            expected,
            f"stdout: {result.stdout.decode('utf-8', errors='backslashreplace')}\n"
            f"stderr: {result.stderr.decode('utf-8', errors='backslashreplace')}",
        )
        return result.stdout

    def scan_json(self, path, *, files_scanned=1):
        result = json.loads(self.run_cli("scan", path, "--json").decode("utf-8"))
        self.assertIs(type(result["files_scanned"]), int)
        self.assertEqual(result["files_scanned"], files_scanned)
        self.assertIsInstance(result["findings"], list)
        for finding in result["findings"]:
            for key in ("path", "rule", "text"):
                self.assertIsInstance(finding[key], str)
                self.assertTrue(finding[key])
            for key in ("line", "column"):
                self.assertIs(type(finding[key]), int)
                self.assertGreaterEqual(finding[key], 1)
        return result["findings"]

    def verify_json(self, before, after, *, expected=0):
        result = json.loads(
            self.run_cli("verify", before, after, "--json", expected=expected).decode("utf-8")
        )
        self.assertIs(result["unchanged"], expected == 0)
        changes = result["changes"]
        self.assertIsInstance(changes, list)
        self.assertEqual(bool(changes), expected == 1)
        for change in changes:
            self.assertIn(change["kind"], {
                "math", "latex-reference", "number", "code", "link", "markdown-citation",
            })
            self.assertIn(change["operation"], {"replace", "insert", "delete"})
            self.assertNotEqual(change["before"], change["after"])
        return changes

    def test_scan_single_document_reports_unicode_finding_and_location(self):
        path = self.write("草稿/声学笔记.txt", "当天完成测量。\r\n不是定稿，而是草稿。\r\n")
        findings = self.scan_json(path)
        contrast = next((item for item in findings if item["rule"] == "contrast"), None)
        self.assertIsNotNone(contrast, findings)
        self.assertEqual(Path(contrast["path"]).name, path.name)
        self.assertEqual((contrast["line"], contrast["column"]), (2, 1))
        self.assertIn("不是", contrast["text"])
        self.run_cli("scan", path)

    def test_scan_reports_each_rule_on_its_own_line(self):
        cases = {
            "contrast": "不是最终结论，而是阶段性结果。",
            "defensive-parenthesis": "本次更新记录格式（并不宣称已完成验证）。",
            "scope": "仅适用于已完成校准的设备。",
            "decorative-dot": "实验 · 数据 · 结论",
            "extra-note": "温馨提示：请查阅正文。",
            "cliche": "把实验数据一次性对清楚。",
            "repeated-question": "能不能复测？能不能补齐记录？",
        }
        path = self.write("rules.txt", "\n".join(cases.values()) + "\n")
        found = {(item["rule"], item["line"]) for item in self.scan_json(path)}
        for line, rule in enumerate(cases, start=1):
            with self.subTest(rule=rule):
                self.assertIn((rule, line), found)

    def test_scan_directory_recurses_and_only_reads_supported_documents(self):
        text = "不是定稿，而是草稿。\n"
        for name in ("first.md", "sub/second.tex", "sub/deep/third.txt", "sub/ignored.csv"):
            self.write(name, text)
        found = {
            Path(item["path"]).name for item in self.scan_json(self.root, files_scanned=3)
        }
        self.assertEqual(found, {"first.md", "second.tex", "third.txt"})

    def test_scan_ignores_tex_comments_and_math(self):
        path = self.write(
            "protected.tex",
            "% 不是定稿，而是草稿。\n"
            r"$\text{不是定稿，而是草稿。}$" "\n"
            r"\(\text{不是定稿，而是草稿。}\)" "\n"
            r"\begin{align}" "\n"
            r"x &= \text{不是定稿，而是草稿。}" "\n"
            r"\end{align}" "\n",
        )
        self.assertEqual(self.scan_json(path), [])

    def test_scan_ignores_markdown_code_blockquote_and_torque_unit(self):
        path = self.write(
            "protected.md",
            "```text\n不是定稿，而是草稿。\n```\n\n"
            "运行 `不是定稿，而是草稿。`。\n\n"
            "> 不是定稿，而是草稿。\n\n"
            "额定扭矩为 20 N·m。也可记为 20 N · m。\n",
        )
        self.assertEqual(self.scan_json(path), [])

    def test_verify_allows_prose_edits_without_changing_technical_content(self):
        protected = (
            r"采用 \(x=2\)，见图~\ref{fig:room} 和文献~\cite{smith2024}。" "\n"
            "额定扭矩为 20 N·m。\n"
        )
        before = self.write("改写前.tex", "值得一提的是，测量在室内进行。\n" + protected)
        after = self.write("改写后.tex", "在室内完成测量。\n\n" + protected)
        self.verify_json(before, after)
        self.run_cli("verify", before, after)

    def test_verify_detects_replacements_of_protected_content(self):
        cases = [
            ("dollar math", "tex", "math", "$x+y$", "$x-y$"),
            ("inline TeX math", "tex", "math", r"\(x\)", r"\(y\)"),
            ("align environment", "tex", "math",
             "\\begin{align}\nx &= y+z\n\\end{align}",
             "\\begin{align}\nx &= y-z\n\\end{align}"),
            ("TeX reference", "tex", "latex-reference", r"\ref{fig:room}", r"\ref{fig:hall}"),
            ("TeX citation", "tex", "latex-reference", r"\cite{wang}", r"\cite{liu}"),
            ("numerical value", "txt", "number", "扭矩为 12.5 N·m。", "扭矩为 13.5 N·m。"),
            ("Markdown citation", "md", "markdown-citation", "[@wang2024]", "[@liu2024]"),
            ("link target", "md", "link", "[原始记录](data/raw.md)", "[原始记录](data/revised.md)"),
            ("inline code", "md", "code", "运行 `run --fast`。", "运行 `run --slow`。"),
            ("fenced code", "md", "code", "```sh\nrun --fast\n```", "```sh\nrun --slow\n```"),
        ]
        for index, (name, ext, kind, original, edited) in enumerate(cases):
            with self.subTest(case=name):
                before = self.write(f"replace/{index}/before.{ext}", original + "\n")
                after = self.write(f"replace/{index}/after.{ext}", edited + "\n")
                changes = self.verify_json(before, after, expected=1)
                self.assertIn((kind, "replace"), {(c["kind"], c["operation"]) for c in changes})

    def test_verify_detects_inserted_and_deleted_numbers(self):
        plain = self.write("plain.txt", "在室内完成测量。\n")
        measured = self.write("measured.txt", "在室内完成测量，温度为 25 °C。\n")
        for before, after, operation in ((plain, measured, "insert"), (measured, plain, "delete")):
            with self.subTest(operation=operation):
                changes = self.verify_json(before, after, expected=1)
                self.assertIn(("number", operation), {(c["kind"], c["operation"]) for c in changes})
        self.run_cli("verify", plain, measured, expected=1)

    def test_verify_allows_editing_prose_link_label(self):
        before = self.write("before.md", "参见[原始记录](data/raw.md)。\n")
        after = self.write("after.md", "[室内测量记录](data/raw.md)列出了结果。\n")
        self.verify_json(before, after)

    def test_verify_keeps_percent_encoded_tex_link_targets(self):
        before = self.write("before.tex", r"\href{https://example.com/a%20b}{旧名称}" "\n")
        after = self.write("after.tex", r"\href{https://example.com/a%20b}{新名称}" "\n")
        changed = self.write("changed.tex", r"\href{https://example.com/a%20c}{新名称}" "\n")
        self.verify_json(before, after)
        changes = self.verify_json(before, changed, expected=1)
        self.assertEqual(changes[0]["kind"], "latex-reference")

    def test_verify_keeps_adjacent_inline_tex_math_separate(self):
        before = self.write("before.tex", "两项是 $x$$y$。\n")
        after = self.write("after.tex", "两项分别为 $x$$z$。\n")
        changes = self.verify_json(before, after, expected=1)
        self.assertEqual(changes[0]["before"][0]["text"], "$y$")
        self.assertEqual(changes[0]["after"][0]["text"], "$z$")

    def test_verify_returns_two_for_usage_read_and_format_errors(self):
        markdown = self.write("valid.md", "完成测量。\n")
        tex = self.write("valid.tex", "完成测量。\n")
        unsupported = self.write("unsupported.csv", "value\n")
        for name, args in (
            ("missing argument", (markdown,)),
            ("missing file", (markdown, self.root / "missing.md")),
            ("different formats", (markdown, tex)),
            ("unsupported format", (unsupported, unsupported)),
        ):
            with self.subTest(case=name):
                self.run_cli("verify", *args, expected=2)

    def test_verify_returns_two_for_unclosed_recognized_structures(self):
        cases = (
            ("md", "```text\ncode\n```\n", "```text\ncode\n"),
            ("tex", "\\begin{align}\nx &= y\n\\end{align}\n", "\\begin{align}\nx &= y\n"),
        )
        for ext, closed, unclosed in cases:
            with self.subTest(format=ext):
                before = self.write(f"closed.{ext}", closed)
                after = self.write(f"unclosed.{ext}", unclosed)
                self.run_cli("verify", before, after, expected=2)


if __name__ == "__main__":
    unittest.main()
