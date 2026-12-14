"""Build 6-tab NHIS/FFM-format CSVs from gov-crawl-results.json.

Usage:
    python build_sheets.py <audit-dir>
"""

import argparse
import csv
import json
from collections import Counter, defaultdict
from pathlib import Path


def main():
    ap = argparse.ArgumentParser(description="Build 6-tab NHIS/FFM-format SEO CSVs")
    ap.add_argument("audit_dir", help="Path to {domain}-audit directory containing gov-crawl-results.json")
    args = ap.parse_args()

    audit_dir = Path(args.audit_dir)
    crawl_path = audit_dir / "gov-crawl-results.json"
    if not crawl_path.exists():
        raise SystemExit(f"Missing {crawl_path}")

    crawl = json.loads(crawl_path.read_text(encoding="utf-8"))
    pages = crawl.get("pages", [])
    endpoints = crawl.get("endpoint_checks", [])
    sheets_dir = audit_dir / "sheets"
    sheets_dir.mkdir(parents=True, exist_ok=True)

    title_counts = Counter(p.get("title", "") for p in pages if p.get("status") == 200 and p.get("title"))
    all_rows, broken_rows = [], []
    dup_groups = defaultdict(list)

    for p in pages:
        u = p["url"]
        st = p.get("status", 0)
        lang = "EN" if "/en/" in u.lower() or u.lower().endswith("/en") else "AR"
        resp_s = round(p.get("ms", 0) / 1000.0, 4)
        cc = p.get("cache_control", "")

        if st != 200:
            all_rows.append([u, st, lang, "", 0, "N/A (Non-200)", "", "", "", "", 0, "N/A", "", "", 0, 0, 0, 0, resp_s, cc, f"HTTP {st}", "Critical"])
            broken_rows.append([u, st, p.get("error") or f"HTTP {st}", "Fix broken route or 301 redirect", "High"])
            continue

        title = p.get("title", "")
        tlen = len(title)
        t_issues = []
        if title_counts.get(title, 0) > 1:
            t_issues.append(f"Duplicate ({title_counts[title]}x)")
            dup_groups[title].append(u)
        if tlen == 0:
            t_issues.append("Missing")
        elif tlen < 30:
            t_issues.append("Too short (<30 chars)")
        title_issue = "; ".join(t_issues) if t_issues else "OK"

        h1s = p.get("h1s", [])
        h1_cnt = len(h1s)
        h1_issue = "Missing H1" if h1_cnt == 0 else (f"Multiple H1s ({h1_cnt})" if h1_cnt > 1 else "OK")
        if any("{{" in h for h in h1s):
            h1_issue = f"Unrendered Vue {{{{...}}}}; {h1_issue}"

        wc = p.get("word_count", 0)
        sc = p.get("schema_count", 0)
        img_tot, img_miss = p.get("img_count", 0), p.get("img_missing_alt", 0)
        issues = []
        if title_issue != "OK":
            issues.append(f"Title: {title_issue}")
        if h1_issue != "OK":
            issues.append(f"H1: {h1_issue}")
        if sc == 0:
            issues.append("Missing JSON-LD Schema")
        if img_miss > 0:
            issues.append(f"{img_miss}/{img_tot} missing alt")
        if 0 <= wc <= 50:
            issues.append(f"Empty/Ultra-thin ({wc} words)")
        if "no-cache" in cc.lower() or "private" in cc.lower():
            issues.append(f"Cache-Control: {cc}")

        prio = "Critical" if any("{{" in h for h in h1s) or h1_cnt == 0 else ("High" if "Duplicate" in title_issue or wc <= 50 else "Medium")
        all_rows.append([
            u, st, lang, title, tlen, title_issue, "", "", "", f"{p.get('lang','')} / {p.get('dir','')}",
            h1_cnt, h1_issue, f"Missing ({sc})" if sc == 0 else f"Present ({sc})", "",
            img_tot, img_miss, 0, wc, resp_s, cc, "; ".join(issues), prio
        ])

    with open(sheets_dir / "all_urls.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow([
            "URL", "Status Code", "Language", "Title", "Title Length", "Title Issue",
            "Meta Description", "Canonical", "Hreflang", "HTML lang/dir", "H1 Count",
            "H1 Issue", "JSON-LD Schema", "Open Graph", "Images Total",
            "Images Missing Alt", "Lazy Loaded Images", "Word Count",
            "Response Time (s)", "Cache-Control", "Issues Summary", "Priority"
        ])
        w.writerows(all_rows)

    for ep in endpoints:
        if ep.get("status") != 200:
            broken_rows.append([ep["url"], ep.get("status"), ep.get("error") or f"Status {ep.get('status')} -> {ep.get('location')}", "Return proper 200 or 301", "Critical"])

    with open(sheets_dir / "broken_urls.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["URL", "Status Code", "Issue / Root Cause", "Recommended Fix", "Priority"])
        w.writerows(broken_rows)

    with open(sheets_dir / "duplicate_titles.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["Duplicate Title", "Page Count", "Sample Affected URLs (up to 10)", "Recommended Fix"])
        for t, urls in sorted(dup_groups.items(), key=lambda x: -len(x[1])):
            w.writerow([t, len(urls), "\n".join(urls[:10]), "Bind unique <title> per page template"])

    print(f"Built CSVs in {sheets_dir}: all_urls={len(all_rows)}, broken={len(broken_rows)}, dups={len(dup_groups)}")


if __name__ == "__main__":
    main()
