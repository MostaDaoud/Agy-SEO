"""Convert clean Markdown into styled `gdocs mutate batch` JSON.

Strips raw backticks/bold markers, converts tables to `insert-table` with `#D8F3DC`
header shading, and converts bullets to native `bullet-list` operations.

Usage:
    python export_gdoc.py FULL-AUDIT-REPORT.md --out ops.json
"""

import argparse
import json
from pathlib import Path


def main():
    ap = argparse.ArgumentParser(description="Export Markdown to styled gdocs batch JSON")
    ap.add_argument("markdown_file", help="Path to Markdown report")
    ap.add_argument("--out", required=True, help="Output JSON path for `gdocs mutate batch -f`")
    args = ap.parse_args()

    lines = Path(args.markdown_file).read_text(encoding="utf-8").splitlines()
    ops = []
    table_buf = []
    bullet_buf = []
    table_idx = 0

    def flush_bullets():
        nonlocal bullet_buf
        if bullet_buf:
            ops.append({"op": "bullet-list", "items": bullet_buf})
            bullet_buf = []

    def flush_table():
        nonlocal table_buf, table_idx
        if not table_buf:
            return
        rows = []
        for line in table_buf:
            if set(line.replace("|", "").replace("-", "").replace(":", "").strip()) == set():
                continue
            cells = [c.strip().replace("**", "").replace("`", "") for c in line.strip().strip("|").split("|")]
            rows.append(cells)
        if rows:
            table_idx += 1
            ops.append({"op": "insert-table", "table_data": rows, "table_header_bold": True})
            ops.append({"op": "style-table", "table": table_idx, "row": 0, "row_span": 1, "bg_color": "#D8F3DC"})
        table_buf = []

    for line in lines:
        s = line.strip()
        if s.startswith("|"):
            flush_bullets()
            table_buf.append(s)
        elif s.startswith(("- ", "* ")):
            flush_table()
            bullet_buf.append(s[2:].strip().replace("**", "").replace("`", ""))
        else:
            flush_table()
            flush_bullets()
            clean = s.replace("**", "").replace("`", "")
            if clean.startswith("# "):
                ops.append({"op": "heading", "text": clean[2:].strip(), "level": "1"})
            elif clean.startswith("## "):
                ops.append({"op": "heading", "text": clean[3:].strip(), "level": "2"})
            elif clean.startswith("### "):
                ops.append({"op": "heading", "text": clean[4:].strip(), "level": "3"})
            elif clean and clean != "---":
                ops.append({"op": "append", "text": clean})

    flush_table()
    flush_bullets()

    Path(args.out).write_text(json.dumps(ops, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Wrote {len(ops)} gdocs batch ops ({table_idx} tables) to {args.out}")


if __name__ == "__main__":
    main()
