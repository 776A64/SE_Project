"""把实验报告 Markdown 渲染为 HTML/PDF。"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

import markdown

ROOT = Path(__file__).resolve().parents[2]
WKHTML = Path(r"D:/wkhtmltopdf/bin/wkhtmltopdf.exe")

CSS = """
@page { margin: 18mm 16mm; }
body { font-family: "Microsoft YaHei", "Segoe UI", sans-serif; font-size: 10.5pt;
       line-height: 1.6; color: #1f2937; max-width: 940px; margin: 0 auto; }
h1 { font-size: 20pt; border-bottom: 3px solid #ff5a3c; padding-bottom: 8px; }
h2 { font-size: 14pt; margin-top: 26px; border-left: 5px solid #ff5a3c; padding-left: 10px; }
h3 { font-size: 11.5pt; margin-top: 18px; }
table { border-collapse: collapse; width: 100%; margin: 10px 0; font-size: 9pt; }
th, td { border: 1px solid #d6dbe5; padding: 5px 7px; text-align: left; vertical-align: top; }
th { background: #f1f4f9; }
code { background: #f3f4f6; padding: 1px 4px; border-radius: 3px; font-size: 9pt;
       font-family: Consolas, monospace; }
pre { background: #0f172a; color: #e5e7eb; padding: 12px 14px; border-radius: 8px;
      font-size: 8.5pt; line-height: 1.5; overflow-x: auto; }
pre code { background: transparent; color: inherit; }
blockquote { border-left: 4px solid #ffb4a2; background: #fff7f5; margin: 8px 0;
             padding: 6px 14px; color: #6b7280; }
img { max-width: 100%; page-break-inside: avoid; }
h2, h3 { page-break-after: avoid; }
tr { page-break-inside: avoid; }
thead { display: table-header-group; }
p { orphans: 3; widows: 3; }
table.shots td { border: 0; padding: 4px; text-align: center; font-size: 8.5pt; color: #4b5563; }
table.shots img { width: 100%; border: 1px solid #e5e7eb; }
table.shots { page-break-inside: avoid; }
ul:last-child { margin-bottom: 0; }
.pagebreak { page-break-after: always; height: 0; margin: 0; }
ul.refs { column-count: 2; column-gap: 26px; font-size: 9pt; line-height: 1.45; }
"""


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("source", nargs="?", default="docs/lab3/实验三报告.md")
    parser.add_argument("--pdf", action="store_true")
    args = parser.parse_args()

    source = (ROOT / args.source).resolve()
    body = markdown.markdown(
        source.read_text(encoding="utf-8"),
        extensions=["tables", "fenced_code", "toc", "sane_lists"],
    )
    body = body.replace(
        '<h2 id="参考文献">参考文献</h2>' + chr(10) + '<ul>',
        '<h2 id="参考文献">参考文献</h2>' + chr(10) + '<ul class="refs">',
    )
    html = (
        "<!doctype html><html lang='zh-CN'><head><meta charset='utf-8'>"
        f"<title>{source.stem}</title><style>{CSS}</style></head><body>{body}</body></html>"
    )
    html_path = source.with_suffix(".html")
    html_path.write_text(html, encoding="utf-8")
    print(f"html: {html_path}")

    if args.pdf:
        if not WKHTML.exists():
            print(f"wkhtmltopdf 不存在: {WKHTML}", file=sys.stderr)
            return 1
        pdf_path = source.with_suffix(".pdf")
        proc = subprocess.run(
            [str(WKHTML), "--enable-local-file-access", "--encoding", "utf-8",
             str(html_path), str(pdf_path)],
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode != 0:
            print(proc.stdout[-2000:], proc.stderr[-2000:], file=sys.stderr)
            return proc.returncode
        print(f"pdf: {pdf_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
