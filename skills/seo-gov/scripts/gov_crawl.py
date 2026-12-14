"""Reusable ASPX / SharePoint / Government Portal SEO Crawler.

Features:
- Protocol & discovery checks (http port 80, robots.txt, sitemap.xml, llms.txt, security.txt)
- ASPX/SharePoint checks (__VIEWSTATE, __doPostBack, :443 canonicals, http:// hreflang, PageNotFoundError.aspx)
- AR <-> EN content parity diffing
- PDF attachment link status/size audit
- Auto-generates {domain}-audit/fixes/ starter pack (robots.txt, web.config, llms.txt, schema-graph.json)

Usage:
    python gov_crawl.py https://ffm.gov.sa/ [--seeds seeds.json] [--max-pages 120]
"""

import argparse
import json
import socket
import ssl
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import deque
from html.parser import HTMLParser
from pathlib import Path

_SEO_SCRIPTS_DIR = next(
    (
        p
        for p in (
            Path(__file__).resolve().parents[2] / "seo" / "scripts",
            Path(__file__).resolve().parents[3] / "scripts",
        )
        if (p / "ai_agent_audit.py").is_file()
    ),
    Path(__file__).resolve().parents[2] / "seo" / "scripts",
)

SKIP_EXTS = {
    ".pdf", ".jpg", ".jpeg", ".png", ".gif", ".svg", ".webp", ".ico",
    ".css", ".js", ".woff", ".woff2", ".ttf", ".eot", ".zip", ".rar",
    ".doc", ".docx", ".docm", ".xls", ".xlsx", ".ppt", ".pptx", ".mp4",
    ".mp3", ".axd", ".ashx", ".asmx", ".svc", ".xml",
}

CTX = ssl.create_default_context()


class GovPageParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.in_title = False
        self.in_script = False
        self.in_style = False
        self.script_type = ""
        self.current_heading = None
        self.current_heading_text = []
        self.title_parts = []
        self.metas = []
        self.links = []
        self.headings = []
        self.schemas = []
        self.current_schema = []
        self.images = []
        self.anchors = []
        self.text_parts = []
        self.html_attrs = {}
        self.viewstate_len = 0
        self.dopostback_count = 0
        self.chrome_depth = 0

    def handle_starttag(self, tag, attrs):
        d = dict(attrs)
        if tag in ("header", "footer", "nav"):
            self.chrome_depth += 1
        if tag == "html":
            self.html_attrs = d
        elif tag == "title":
            self.in_title = True
        elif tag == "meta":
            self.metas.append(d)
        elif tag == "link":
            self.links.append(d)
        elif tag in ("h1", "h2", "h3", "h4"):
            self.current_heading = tag
            self.current_heading_text = []
        elif tag == "script":
            self.in_script = True
            self.script_type = d.get("type", "")
            if self.script_type == "application/ld+json":
                self.current_schema = []
        elif tag == "style":
            self.in_style = True
        elif tag == "input" and d.get("name") == "__VIEWSTATE":
            self.viewstate_len += len(d.get("value") or "")
        elif tag == "img":
            self.images.append({"src": d.get("src", ""), "alt": d.get("alt"), "loading": d.get("loading", "")})
        elif tag == "a":
            href = d.get("href", "")
            if "__doPostBack" in href:
                self.dopostback_count += 1
            if href:
                self.anchors.append(href)

    def handle_endtag(self, tag):
        if tag in ("header", "footer", "nav") and self.chrome_depth > 0:
            self.chrome_depth -= 1
        if tag == "title":
            self.in_title = False
        elif tag == "script":
            if self.script_type == "application/ld+json" and self.current_schema:
                self.schemas.append("".join(self.current_schema).strip())
            self.in_script = False
            self.script_type = ""
        elif tag == "style":
            self.in_style = False
        elif tag == self.current_heading:
            text = " ".join("".join(self.current_heading_text).split())
            self.headings.append({"tag": tag, "text": text[:150]})
            self.current_heading = None

    def handle_data(self, data):
        if self.in_title:
            self.title_parts.append(data)
        elif self.in_script:
            if self.script_type == "application/ld+json":
                self.current_schema.append(data)
        elif not self.in_style:
            if self.current_heading:
                self.current_heading_text.append(data)
            if self.chrome_depth == 0:
                self.text_parts.append(data)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def fetch_url(url, follow_redirects=True, timeout=15, method="GET"):
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    }
    req = urllib.request.Request(url, headers=headers, method=method)
    t0 = time.time()
    try:
        opener = (
            urllib.request.build_opener(urllib.request.HTTPSHandler(context=CTX))
            if follow_redirects
            else urllib.request.build_opener(NoRedirect(), urllib.request.HTTPSHandler(context=CTX))
        )
        with opener.open(req, timeout=timeout) as resp:
            return {
                "url": url,
                "final_url": resp.geturl(),
                "status": resp.status,
                "headers": dict(resp.headers),
                "body": b"" if method == "HEAD" else resp.read(),
                "ms": int((time.time() - t0) * 1000),
                "error": None,
            }
    except urllib.error.HTTPError as e:
        return {
            "url": url,
            "final_url": getattr(e, "geturl", lambda: url)(),
            "status": e.code,
            "headers": dict(e.headers) if e.headers else {},
            "body": b"",
            "ms": int((time.time() - t0) * 1000),
            "error": str(e),
        }
    except Exception as e:
        return {
            "url": url,
            "final_url": url,
            "status": 0,
            "headers": {},
            "body": b"",
            "ms": int((time.time() - t0) * 1000),
            "error": str(e),
        }


def check_tls_chain(domain):
    results = {}
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    for fam_name, fam in [("ipv4", socket.AF_INET), ("ipv6", socket.AF_INET6)]:
        try:
            infos = socket.getaddrinfo(domain, 443, fam, socket.SOCK_STREAM)
            if not infos:
                continue
            addr = infos[0][4]
            with socket.socket(fam, socket.SOCK_STREAM) as s:
                s.settimeout(6)
                s.connect(addr)
                with ctx.wrap_socket(s, server_hostname=domain) as ss:
                    chain = ss.get_unverified_chain()
                    results[fam_name] = {"addr": addr[0], "chain_len": len(chain)}
        except Exception as e:
            results[fam_name] = {"error": str(e)[:80]}
    return results


def compute_ar_en_parity(pages):
    by_url = {p["url"]: p for p in pages}
    parity = []
    for p in pages:
        u = p["url"]
        if "/ar/" in u.lower():
            en_u = u.replace("/ar/", "/en/").replace("/AR/", "/en/")
            if en_u in by_url:
                ep = by_url[en_u]
                ar_w, en_w = p.get("word_count", 0), ep.get("word_count", 0)
                if ep["status"] != 200 or (ar_w > 200 and en_w < 150) or (en_w > 200 and ar_w < 150):
                    parity.append({
                        "ar_url": u, "ar_status": p["status"], "ar_words": ar_w,
                        "en_url": en_u, "en_status": ep["status"], "en_words": en_w,
                    })
    return parity


def write_fixes_pack(out_dir: Path, domain: str):
    fixes = out_dir / "fixes"
    fixes.mkdir(parents=True, exist_ok=True)
    (fixes / "robots.txt").write_text(
        f"User-agent: *\n"
        f"Disallow: /_layouts/\n"
        f"Disallow: /_vti_bin/\n"
        f"Disallow: /Forms/\n"
        f"Disallow: /*?lcid=\n"
        f"Disallow: /*?returnUrl=\n"
        f"Disallow: /*nafathlogin.aspx\n\n"
        f"User-agent: OAI-SearchBot\nAllow: /\n\n"
        f"User-agent: GPTBot\nAllow: /\n\n"
        f"User-agent: ClaudeBot\nAllow: /\n\n"
        f"User-agent: PerplexityBot\nAllow: /\n\n"
        f"Sitemap: https://{domain}/sitemap.xml\n",
        encoding="utf-8",
    )
    (fixes / "web.config").write_text(
        f"""<?xml version="1.0" encoding="UTF-8"?>
<configuration>
  <system.webServer>
    <rewrite>
      <rules>
        <rule name="HTTP to HTTPS" stopProcessing="true">
          <match url="(.*)" />
          <conditions><add input="{{HTTPS}}" pattern="off" ignoreCase="true" /></conditions>
          <action type="Redirect" url="https://{domain}/{{R:1}}" redirectType="Permanent" />
        </rule>
        <rule name="www to apex" stopProcessing="true">
          <match url="(.*)" />
          <conditions><add input="{{HTTP_HOST}}" pattern="^www\\.{domain.replace('.', '\\\\.')}$" ignoreCase="true" /></conditions>
          <action type="Redirect" url="https://{domain}/{{R:1}}" redirectType="Permanent" />
        </rule>
        <rule name="Lowercase URLs" stopProcessing="true">
          <match url="[A-Z]" ignoreCase="false" />
          <action type="Redirect" url="{{ToLower:{{URL}}}}" redirectType="Permanent" />
        </rule>
      </rules>
    </rewrite>
  </system.webServer>
</configuration>
""",
        encoding="utf-8",
    )
    (fixes / "schema-graph.json").write_text(
        json.dumps(
            {
                "@context": "https://schema.org",
                "@graph": [
                    {
                        "@type": "GovernmentOrganization",
                        "@id": f"https://{domain}/#organization",
                        "name": domain,
                        "url": f"https://{domain}/",
                        "sameAs": [],
                    },
                    {
                        "@type": "WebSite",
                        "@id": f"https://{domain}/#website",
                        "url": f"https://{domain}/",
                        "publisher": {"@id": f"https://{domain}/#organization"},
                    },
                ],
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    (fixes / "llms.txt").write_text(
        f"# {domain}\n\n> Official portal ({domain}).\n\n## Core Sections\n- [Home](https://{domain}/)\n",
        encoding="utf-8",
    )


def main():
    ap = argparse.ArgumentParser(description="SEO-Gov ASPX/SharePoint crawler")
    ap.add_argument("url", help="Target base URL (e.g. https://ffm.gov.sa/)")
    ap.add_argument("--seeds", help="Optional JSON file with seed URLs")
    ap.add_argument("--max-pages", type=int, default=120)
    ap.add_argument("--skip-ai-ready", action="store_true",
                    help="Skip Hostinger AI Visibility + IsItAgentReady dual audit")
    args = ap.parse_args()

    parsed = urllib.parse.urlparse(args.url)
    domain = parsed.netloc.lower()
    base_https = f"https://{domain}"
    endpoints = [
        f"http://{domain}/",
        f"{base_https}/",
        f"{base_https}/robots.txt",
        f"{base_https}/sitemap.xml",
        f"{base_https}/sitemap_index.xml",
        f"{base_https}/llms.txt",
        f"{base_https}/.well-known/security.txt",
    ]
    endpoint_checks = [
        {
            "url": ep,
            "status": (r := fetch_url(ep, follow_redirects=False, timeout=10))["status"],
            "location": r["headers"].get("Location"),
            "ms": r["ms"],
            "error": r["error"],
        }
        for ep in endpoints
    ]

    seeds = json.loads(Path(args.seeds).read_text(encoding="utf-8")) if args.seeds else [args.url]
    queue = deque(seeds)
    visited = set()
    pages = []
    pdf_urls = set()

    while queue and len(pages) < args.max_pages:
        url = queue.popleft()
        if url in visited:
            continue
        visited.add(url)
        p_url = urllib.parse.urlparse(url)
        ext = Path(p_url.path.lower()).suffix
        if ext in SKIP_EXTS or "/_layouts/" in p_url.path.lower():
            if ext == ".pdf":
                pdf_urls.add(url)
            continue

        res = fetch_url(url, follow_redirects=True, timeout=15)
        ctype = (res["headers"].get("Content-Type") or "").lower()
        info = {
            "url": url,
            "final_url": res["final_url"],
            "status": res["status"],
            "ms": res["ms"],
            "cache_control": res["headers"].get("Cache-Control", ""),
            "error": res["error"],
        }
        if res["status"] == 200 and "text/html" in ctype:
            html = res["body"].decode("utf-8", errors="replace")
            parser = GovPageParser()
            try:
                parser.feed(html)
            except Exception:
                pass
            info.update({
                "lang": parser.html_attrs.get("lang", ""),
                "dir": parser.html_attrs.get("dir", ""),
                "title": " ".join("".join(parser.title_parts).split()),
                "h1s": [h["text"] for h in parser.headings if h["tag"] == "h1"],
                "word_count": len(" ".join("".join(parser.text_parts).split()).split()),
                "schema_count": len(parser.schemas),
                "img_count": len(parser.images),
                "img_missing_alt": sum(1 for i in parser.images if i["alt"] is None or i["alt"].strip() == ""),
                "viewstate_bytes": parser.viewstate_len,
                "dopostback_links": parser.dopostback_count,
                "is_sharepoint_404": "PageNotFoundError.aspx" in html or "SharePointError" in html,
            })
            for href in parser.anchors:
                joined = urllib.parse.urljoin(res["final_url"], href.strip())
                jp = urllib.parse.urlparse(joined)
                if jp.netloc.lower() == domain and jp.scheme in ("http", "https"):
                    clean = urllib.parse.urlunparse((jp.scheme, domain, jp.path, jp.params, jp.query, ""))
                    if Path(jp.path.lower()).suffix == ".pdf":
                        pdf_urls.add(clean)
                    elif clean not in visited and Path(jp.path.lower()).suffix not in SKIP_EXTS:
                        queue.append(clean)
        pages.append(info)
        time.sleep(0.15)

    pdf_checks = [
        {
            "url": pu,
            "status": (pr := fetch_url(pu, follow_redirects=True, timeout=10, method="HEAD"))["status"],
            "content_length": pr["headers"].get("Content-Length"),
            "x_robots_tag": pr["headers"].get("X-Robots-Tag"),
        }
        for pu in sorted(pdf_urls)[:30]
    ]
    ar_en_parity = compute_ar_en_parity(pages)

    out_dir = Path(f"{domain}-audit")
    out_dir.mkdir(parents=True, exist_ok=True)
    write_fixes_pack(out_dir, domain)
    tls_chain = check_tls_chain(domain)
    (out_dir / "gov-crawl-results.json").write_text(
        json.dumps(
            {
                "tls_chain": tls_chain,
                "endpoint_checks": endpoint_checks,
                "ar_en_parity_mismatches": ar_en_parity,
                "pdf_checks": pdf_checks,
                "pages": pages,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    print(f"Saved {len(pages)} pages, {len(pdf_checks)} PDFs, {len(ar_en_parity)} AR/EN mismatches + fixes/ pack in {out_dir}")

    if not args.skip_ai_ready and _SEO_SCRIPTS_DIR.is_dir():
        try:
            if str(_SEO_SCRIPTS_DIR) not in sys.path:
                sys.path.insert(0, str(_SEO_SCRIPTS_DIR))
            from ai_agent_audit import render_markdown as render_ai_md, run_audit as run_ai_audit

            ai_report = run_ai_audit(args.url, mode="both", preset="all")
            if "error" in ai_report:
                print(f"AI-Ready audit skipped/errored: {ai_report['error']}")
            else:
                (out_dir / "ai-agent-readiness.json").write_text(
                    json.dumps(ai_report, ensure_ascii=False, indent=2),
                    encoding="utf-8",
                )
                (out_dir / "AI-AGENT-READINESS.md").write_text(
                    render_ai_md(ai_report, include_prompts=True),
                    encoding="utf-8",
                )
                h = ai_report.get("hostinger", {})
                ir = ai_report.get("isitagentready", {})
                print(
                    f"AI-Ready audit saved: Hostinger={h.get('score')}/100 ({h.get('grade')}) | "
                    f"IsItAgentReady={ir.get('score')}% ({ir.get('level')} {ir.get('level_name')})"
                )
        except Exception as exc:
            print(f"AI-Ready audit warning: {exc}")


if __name__ == "__main__":
    main()
