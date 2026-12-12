#!/usr/bin/env python3
import ast
import io
import sys
import tokenize
from dataclasses import dataclass
from itertools import pairwise
from pathlib import Path
from typing import override

PY_SUFFIXES = {".py", ".pyi"}
JS_SUFFIXES = {".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".mts", ".cts"}
PY_PRAGMAS = ("type:", "noqa", "pyright:", "fmt:")
JS_PRAGMAS = ("eslint-disable", "eslint-enable", "@ts-expect-error")


@dataclass(frozen=True)
class Violation:
    path: str
    line: int
    message: str

    @override
    def __str__(self) -> str:
        return f"{self.path}:{self.line}: {self.message}"


def _is_py_pragma(comment: str) -> bool:
    return comment.startswith("#!") or comment.lstrip("#").strip().startswith(PY_PRAGMAS)


def _is_js_pragma(comment: str) -> bool:
    return comment.lstrip("/*").strip().startswith(JS_PRAGMAS)


def _consecutive(path: str, lines: list[int]) -> list[Violation]:
    violations: list[Violation] = []
    reported: set[int] = set()
    for previous, current in pairwise(lines):
        if current == previous + 1 and previous not in reported:
            violations.append(Violation(path, previous, "comment spans several lines, keep it to one line"))
            reported.update({previous, current})
        elif current == previous + 1:
            reported.add(current)
    return violations


def check_python(path: str, source: str) -> list[Violation]:
    comment_lines: list[int] = []
    code_lines: set[int] = set()
    for token in tokenize.generate_tokens(io.StringIO(source).readline):
        if token.type == tokenize.COMMENT:
            if not _is_py_pragma(token.string):
                comment_lines.append(token.start[0])
        elif token.type not in {tokenize.NL, tokenize.NEWLINE, tokenize.INDENT, tokenize.DEDENT, tokenize.ENDMARKER}:
            code_lines.update(range(token.start[0], token.end[0] + 1))
    standalone = [line for line in comment_lines if line not in code_lines]
    violations = _consecutive(path, standalone)

    for node in ast.walk(ast.parse(source, filename=path)):
        if not isinstance(node, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef):
            continue
        first = node.body[0] if node.body else None
        if (
            isinstance(first, ast.Expr)
            and isinstance(first.value, ast.Constant)
            and isinstance(first.value.value, str)
            and first.end_lineno is not None
            and first.end_lineno > first.lineno
        ):
            violations.append(Violation(path, first.lineno, "multi-line docstring, keep it to one line"))
    return violations


@dataclass
class _JsComment:
    start_line: int
    end_line: int
    text: str
    standalone: bool


class _JsScanner:
    def __init__(self, source: str) -> None:
        self.source = source
        self.i = 0
        self.line = 1
        self.line_has_code = False
        self.brace_depth = 0
        self.template_depths: list[int] = []
        self.comments: list[_JsComment] = []

    def scan(self) -> list[_JsComment]:
        while self.i < len(self.source):
            char = self.source[self.i]
            pair = self.source[self.i : self.i + 2]
            if char == "\n":
                self.line += 1
                self.line_has_code = False
                self.i += 1
            elif pair in {"//", "/*"}:
                self._comment(pair)
            elif char in {"'", '"'}:
                self._string(char)
            elif char == "`" or (char == "}" and self.template_depths and self.template_depths[-1] == self.brace_depth):
                if char == "}":
                    _ = self.template_depths.pop()
                self._template()
            else:
                self._code(char)
        return self.comments

    def _comment(self, opener: str) -> None:
        closer, extra = ("\n", 0) if opener == "//" else ("*/", 2)
        end = self.source.find(closer, self.i + 2)
        end = len(self.source) if end == -1 else end + extra
        text = self.source[self.i : end]
        end_line = self.line + text.count("\n")
        self.comments.append(_JsComment(self.line, end_line, text, standalone=not self.line_has_code))
        self.line = end_line
        self.i = end

    def _string(self, quote: str) -> None:
        self.i += 1
        while self.i < len(self.source) and self.source[self.i] not in {quote, "\n"}:
            self.i += 2 if self.source[self.i] == "\\" else 1
        self.i += 1
        self.line_has_code = True

    def _template(self) -> None:
        self.i += 1
        self.line_has_code = True
        while self.i < len(self.source):
            char = self.source[self.i]
            if char == "`":
                self.i += 1
                return
            if char == "\\":
                self.i += 2
                continue
            if self.source[self.i : self.i + 2] == "${":
                self.template_depths.append(self.brace_depth)
                self.i += 2
                return
            if char == "\n":
                self.line += 1
            self.i += 1

    def _code(self, char: str) -> None:
        if char == "{":
            self.brace_depth += 1
        elif char == "}":
            self.brace_depth -= 1
        if not char.isspace():
            self.line_has_code = True
        self.i += 1


def check_js(path: str, source: str) -> list[Violation]:
    violations: list[Violation] = []
    line_comments: list[int] = []
    for comment in _JsScanner(source).scan():
        if _is_js_pragma(comment.text):
            continue
        if comment.end_line > comment.start_line:
            violations.append(Violation(path, comment.start_line, "multi-line block comment, keep it to one line"))
        elif comment.standalone:
            line_comments.append(comment.start_line)
    return violations + _consecutive(path, line_comments)


def check_file(path: str) -> list[Violation]:
    suffix = Path(path).suffix
    if suffix not in PY_SUFFIXES | JS_SUFFIXES:
        return []
    source = Path(path).read_text(encoding="utf-8")
    if suffix in JS_SUFFIXES:
        return check_js(path, source)
    try:
        return check_python(path, source)
    except SyntaxError, tokenize.TokenError:
        return []


def main(paths: list[str]) -> int:
    violations = [violation for path in paths for violation in check_file(path)]
    _ = sys.stdout.write("".join(f"{violation}\n" for violation in violations))
    return 1 if violations else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
