"""统计 app/、tests/、scripts/ 下 Python 文件的有效代码行。

有效行指含代码 token 的物理行:空行与纯注释行不计,docstring 计入代码行。
同时输出原始行数,按目录汇总为 Markdown 表格。

用法::

    python scripts/count_lines.py
"""

from __future__ import annotations

import io
import sys
import tokenize
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TARGET_DIRS: tuple[str, ...] = ("app", "tests", "scripts")
_IGNORED_TOKENS: frozenset[int] = frozenset(
    {
        tokenize.COMMENT,
        tokenize.NL,
        tokenize.NEWLINE,
        tokenize.INDENT,
        tokenize.DEDENT,
        tokenize.ENCODING,
        tokenize.ENDMARKER,
    }
)


def _code_lines_by_token(text: str) -> set[int]:
    """返回含代码 token 的物理行号集合(多行字符串覆盖其全部行)。"""
    lines: set[int] = set()
    for token in tokenize.generate_tokens(io.StringIO(text).readline):
        if token.type in _IGNORED_TOKENS:
            continue
        for line_no in range(token.start[0], token.end[0] + 1):
            lines.add(line_no)
    return lines


def _count_file(path: Path) -> tuple[int, int]:
    """返回单个文件的 (原始行数, 有效行数);语法错误时退化为逐行判断。"""
    text = path.read_text(encoding="utf-8")
    raw_lines = len(text.splitlines())
    try:
        effective = len(_code_lines_by_token(text))
    except (SyntaxError, IndentationError, tokenize.TokenError):
        effective = sum(
            1
            for line in text.splitlines()
            if line.strip() and not line.strip().startswith("#")
        )
    return raw_lines, effective


def _collect(directory: Path) -> list[Path]:
    """返回目录下全部 .py 文件(跳过 __pycache__),按路径排序。"""
    return sorted(
        path
        for path in directory.rglob("*.py")
        if "__pycache__" not in path.parts
    )


def main() -> int:
    """输出按目录汇总的 Markdown 表格,返回退出码 0。"""
    rows = [
        "| 目录 | 文件数 | 原始行数 | 有效行数 |",
        "| --- | ---: | ---: | ---: |",
    ]
    total_files = 0
    total_raw = 0
    total_effective = 0
    for name in TARGET_DIRS:
        directory = ROOT / name
        files = _collect(directory) if directory.is_dir() else []
        raw_sum = 0
        effective_sum = 0
        for path in files:
            raw_lines, effective = _count_file(path)
            raw_sum += raw_lines
            effective_sum += effective
        rows.append(f"| {name}/ | {len(files)} | {raw_sum} | {effective_sum} |")
        total_files += len(files)
        total_raw += raw_sum
        total_effective += effective_sum
    rows.append(
        f"| **合计** | **{total_files}** | **{total_raw}** | **{total_effective}** |"
    )
    print("Python 有效代码行统计(排除空行与纯注释行,docstring 计入代码):")
    print()
    print("\n".join(rows))
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main())
