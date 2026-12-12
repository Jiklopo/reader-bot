from pathlib import Path

import pytest
from check_comments import check_file, main


def lines(path: Path, source: str) -> list[int]:
    _ = path.write_text(source)
    return [violation.line for violation in check_file(str(path))]


@pytest.fixture
def py(tmp_path: Path) -> Path:
    return tmp_path / "sample.py"


@pytest.fixture
def ts(tmp_path: Path) -> Path:
    return tmp_path / "sample.tsx"


@pytest.mark.parametrize(
    "source",
    [
        "x = 1\n",
        "# one line\nx = 1\n",
        "x = 1  # trailing\ny = 2  # trailing\n",
        "#!/usr/bin/env python3\n# one line\n",
        "x = 1  # type: ignore\n# pyright: basic\n# noqa\n",
        'def f() -> None:\n    """One line."""\n',
        's = """\nnot a docstring\n"""\n',
        "# first\nx = 1\n# second\n",
    ],
)
def test_python_allowed(py: Path, source: str) -> None:
    assert lines(py, source) == []


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("# first\n# second\nx = 1\n", [1]),
        ("x = 1\n    # a\n    # b\n    # c\ny = 2\n# d\n# e\n", [2, 6]),
        ('"""Module.\n\nMore.\n"""\n', [1]),
        ('class A:\n    """Doc\n    more."""\n', [2]),
        ('async def f() -> None:\n    """Doc\n    more."""\n', [2]),
    ],
)
def test_python_violations(py: Path, source: str, expected: list[int]) -> None:
    assert lines(py, source) == expected


@pytest.mark.parametrize(
    "source",
    [
        "const a = 1;\n",
        "// one line\nconst a = 1;\n",
        "const a = 1; // trailing\nconst b = 2; // trailing\n",
        "/* one line */\n",
        "// eslint-disable-next-line no-console\n// @ts-expect-error legacy\nfoo();\n",
        "const url = 'http://example.com';\nconst u2 = \"https://x\";\n",
        "const t = `\n// not a comment\n/* nor this\n*/`;\n",
        "const t = `${a ? `//x` : '/*'}`;\n// one\n",
        "<div>{/* jsx comment */}</div>;\n",
    ],
)
def test_js_allowed(ts: Path, source: str) -> None:
    assert lines(ts, source) == []


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("// first\n// second\nconst a = 1;\n", [1]),
        ("/*\n * block\n */\nconst a = 1;\n", [1]),
        ("const a = 1;\n/** doc\n */\n", [2]),
        ("const t = `${x}`;\n// a\n// b\n", [2]),
    ],
)
def test_js_violations(ts: Path, source: str, expected: list[int]) -> None:
    assert lines(ts, source) == expected


@pytest.mark.parametrize("source", ["def broken(:\n# a\n# b\n", "x = (\n# a\n# b\n"])
def test_unparsable_python_is_skipped(py: Path, source: str) -> None:
    assert lines(py, source) == []


def test_ignores_other_files(tmp_path: Path) -> None:
    assert lines(tmp_path / "notes.md", "# a\n# b\n") == []


def test_main_exit_code(py: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _ = py.write_text("# a\n# b\n")

    assert main([str(py)]) == 1
    assert f"{py}:1:" in capsys.readouterr().out
