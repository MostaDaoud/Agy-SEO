#!/usr/bin/env python3
"""Local AI Visibility & Agent Readiness Auditor.

Combines two industry agent-readiness methodologies into one deterministic,
SSRF-safe local audit tool for ``/seo``:

1. **Hostinger AI Visibility Checker** (26 checks across 6 scoring themes =
   100 points, Grade A-F): Discovery (17), Access (20), Readability (20),
   Understanding (21), Trust (12), and Actions (10).
2. **Cloudflare IsItAgentReady** (23 checks across 5 categories, 0-100% score +
   Level 1-5 maturity badge, with ``all`` / ``content`` / ``api`` presets):
   Discoverability, Content Accessibility, Bot Access Control, API/Auth/MCP &
   Skill Discovery, and conditional Commerce.

Every HTTP request passes through ``url_safety.safe_requests_get`` (SSRF and DNS
rebinding protected). Fetched pages and metadata are untrusted external data
and are truncated before entering findings.

Usage:
    python ai_agent_audit.py https://example.com
    python ai_agent_audit.py https://example.com --mode both --preset all --json
    python ai_agent_audit.py https://example.com --mode hostinger --prompts
    python ai_agent_audit.py https://example.com --mode isitagentready --preset content
    python ai_agent_audit.py https://example.com --out-dir example.com-audit

Exit codes:
    0  audit completed
    1  homepage unreachable
    2  bad arguments or SSRF guard rejection
"""

from __future__ import annotations

import argparse
import datetime as _dt
import json
import os
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Optional
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup

_SCRIPTS_DIR = os.path.dirname(os.path.abspath(__file__))
if _SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, _SCRIPTS_DIR)

from agentic_check import (  # noqa: E402
    BROWSER_UA,
    CHALLENGE_MARKERS,
    CHECKED_ON,
    MAX_BODY,
    MAX_SCRIPTS,
    evaluate_llms_txt,
    is_allowed,
    js_shell_marker,
    parse_content_signal,
    parse_link_header,
    parse_robots,
    select_group,
    validate_ai_catalog,
)
from url_safety import (  # noqa: E402
    MAX_JSON_DEPTH,
    URLSafetyError,
    decode_body,
    json_depth_exceeds,
    safe_requests_get,
)

try:
    import lxml  # noqa: F401

    _HTML_PARSER = "lxml"
except ImportError:
    _HTML_PARSER = "html.parser"

# Expanded 20-bot AI list aligned with IsItAgentReady + Hostinger checks.
ISITAGENTREADY_BOTS = [
    ("GPTBot", "OpenAI", "training"),
    ("OAI-SearchBot", "OpenAI", "search"),
    ("ChatGPT-User", "OpenAI", "user"),
    ("ClaudeBot", "Anthropic", "training"),
    ("Claude-SearchBot", "Anthropic", "search"),
    ("Claude-User", "Anthropic", "user"),
    ("anthropic-ai", "Anthropic", "training"),
    ("PerplexityBot", "Perplexity", "search"),
    ("Perplexity-User", "Perplexity", "user"),
    ("Google-Extended", "Google", "control"),
    ("GoogleOther", "Google", "training"),
    ("Applebot-Extended", "Apple", "control"),
    ("CCBot", "Common Crawl", "training"),
    ("Bytespider", "ByteDance", "training"),
    ("Amazonbot", "Amazon", "training"),
    ("Meta-ExternalAgent", "Meta", "training"),
    ("Meta-ExternalFetcher", "Meta", "user"),
    ("cohere-ai", "Cohere", "training"),
    ("DuckAssistBot", "DuckDuckGo", "search"),
    ("YouBot", "You.com", "search"),
]

HOSTINGER_PROBE_UAS = {
    "GPTBot": "Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko; compatible; GPTBot/1.3; +https://openai.com/gptbot)",
    "OAI-SearchBot": "Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko; compatible; OAI-SearchBot/1.3; +https://openai.com/searchbot)",
    "ChatGPT-User": "Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko; compatible; ChatGPT-User/1.0; +https://openai.com/bot)",
    "ClaudeBot": "Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko; compatible; ClaudeBot/1.0; +claudebot@anthropic.com)",
    "PerplexityBot": "Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko; compatible; PerplexityBot/1.0; +https://perplexity.ai/perplexitybot)",
}

AGENT_LINK_RELS = {
    "service-desc",
    "describedby",
    "api-catalog",
    "ai-catalog",
    "alternate",
    "llms",
    "llms-txt",
}

TRUST_PAGE_PATTERNS = {
    "about": re.compile(
        r"(?:^|/)(?:about(?:-us)?|company|who-we-are|our-story)(?:/|$|\.)|\b(?:about us|about|company|who we are|من نحن|عن )\b",
        re.I,
    ),
    "contact": re.compile(
        r"(?:^|/)(?:contact(?:-us)?|support|help|get-in-touch)(?:/|$|\.)|\b(?:contact us|contact|get in touch|اتصل بنا|تواصل)\b",
        re.I,
    ),
    "legal": re.compile(
        r"(?:^|/)(?:privacy(?:-policy)?|terms(?:-of-(?:service|use))?|legal|gdpr|cookies?)(?:/|$|\.)|\b(?:privacy|terms|legal|سياسة الخصوصية|الشروط)\b",
        re.I,
    ),
}

PRICING_LINK_RE = re.compile(
    r"(?:^|/)(?:pricing|plans?|packages?|shop|store|products?|buy|subscribe|checkout)(?:/|$|\.)|\b(?:pricing|plans|packages|shop|store|الأسعار|الباقات)\b",
    re.I,
)

ECOMMERCE_SIGNAL_RE = re.compile(
    r'(?:/cart|/checkout|/shop|/products|/collections|add to cart|woocommerce|shopify|"@type"\s*:\s*"(?:Product|Offer|Store)")',
    re.I,
)

RECENT_DAYS_LIMIT = 365
FRESH_DAYS_LIMIT = 90
DOH_ENDPOINT = "https://cloudflare-dns.com/dns-query"


# --------------------------------------------------------------------------- helpers


def _soup(html: str) -> BeautifulSoup:
    return BeautifulSoup(html, _HTML_PARSER)


def _visible_words(html: str) -> tuple[int, str]:
    soup = _soup(html)
    for tag in soup(["script", "style", "noscript", "template", "svg"]):
        tag.decompose()
    text = soup.get_text(" ", strip=True)
    return len(text.split()), text


def _normalize_url(url: str) -> str:
    url = url.strip()
    if "://" not in url:
        url = "https://" + url
    return url


def _site_root(url: str) -> str:
    parsed = urlparse(_normalize_url(url))
    return f"{parsed.scheme}://{parsed.netloc}"


def _ctype(rec: dict) -> str:
    return (rec.get("headers") or {}).get("content-type", "").lower()


def _vary_covers_accept(vary: str) -> bool:
    tokens = {t.strip().lower() for t in str(vary or "").split(",")}
    return "accept" in tokens or "*" in tokens


def _is_challenged(rec: dict) -> bool:
    headers = rec.get("headers") or {}
    if headers.get("cf-mitigated") == "challenge":
        return True
    if rec.get("status") in (401, 403, 429, 503):
        return True
    text = (rec.get("text") or "").lower()
    return len(text) < 30000 and any(m in text for m in CHALLENGE_MARKERS)


def _safe_json(text: str) -> tuple[bool, Any, Optional[str]]:
    if not text or not text.strip():
        return False, None, "empty response"
    if json_depth_exceeds(text):
        return False, None, f"JSON nested deeper than {MAX_JSON_DEPTH} levels"
    try:
        return True, json.loads(text), None
    except (ValueError, RecursionError) as exc:
        return False, None, f"{type(exc).__name__}: {str(exc)[:140]}"


class Fetcher:
    """Single-threaded cached HTTP fetcher backed by url_safety."""

    def __init__(self, timeout: int = 12):
        self.timeout = timeout
        self._cache: dict[tuple[str, tuple[tuple[str, str], ...]], dict] = {}

    def get(self, url: str, *, headers: Optional[dict[str, str]] = None) -> dict:
        hdrs = headers or {}
        key = (url, tuple(sorted((k.lower(), v) for k, v in hdrs.items())))
        if key in self._cache:
            return self._cache[key]

        rec: dict[str, Any] = {
            "url": url,
            "status": None,
            "headers": {},
            "text": "",
            "final_url": None,
            "hops": [],
            "error": None,
            "truncated": False,
        }
        try:
            resp = safe_requests_get(
                url,
                timeout=self.timeout,
                headers=hdrs,
                allow_redirects=True,
                stream=True,
            )
            body = resp.raw.read(MAX_BODY + 1, decode_content=True) or b""
            resp.close()
        except URLSafetyError as exc:
            rec["error"] = f"blocked by url_safety: {exc}"
            self._cache[key] = rec
            return rec
        except Exception as exc:
            rec["error"] = f"{type(exc).__name__}: {exc}"[:240]
            self._cache[key] = rec
            return rec

        rec["status"] = resp.status_code
        rec["final_url"] = resp.url
        rec["hops"] = [
            {"status": h.status_code, "url": h.url, "location": h.headers.get("location")}
            for h in (resp.history or [])
        ]
        rec["headers"] = {k.lower(): v for k, v in resp.headers.items()}
        rec["truncated"] = len(body) > MAX_BODY
        rec["text"] = decode_body(body[:MAX_BODY], rec["headers"].get("content-type", "")).lstrip("\ufeff")
        self._cache[key] = rec
        return rec


# --------------------------------------------------------------------------- shared probes


def _extract_jsonld(soup: BeautifulSoup) -> dict:
    blocks = []
    errors = []
    types: list[str] = []
    nodes: list[dict] = []

    def walk(obj: Any) -> None:
        if isinstance(obj, list):
            for item in obj:
                walk(item)
        elif isinstance(obj, dict):
            t = obj.get("@type")
            if isinstance(t, list):
                types.extend(str(x) for x in t if x)
            elif isinstance(t, str) and t:
                types.append(t)
            nodes.append(obj)
            graph = obj.get("@graph")
            if graph is not None:
                walk(graph)

    for tag in soup.find_all("script", attrs={"type": re.compile(r"application/ld\+json", re.I)}):
        raw = tag.string or tag.get_text() or ""
        ok, parsed, err = _safe_json(raw)
        if not ok:
            errors.append(err or "invalid JSON-LD")
            continue
        blocks.append(parsed)
        walk(parsed)

    unique_types = sorted(set(types))
    org_types = {"Organization", "LocalBusiness", "Corporation", "OnlineBusiness",
                 "EducationalOrganization", "GovernmentOrganization", "MedicalOrganization",
                 "NGO", "NewsMediaOrganization", "Store", "Restaurant"}
    org_nodes = []
    for n in nodes:
        t = n.get("@type")
        tset = set(t) if isinstance(t, list) else ({t} if isinstance(t, str) else set())
        if tset & org_types:
            org_nodes.append(n)

    complete_org = any(
        bool(n.get("name")) and bool(n.get("url") or n.get("@id"))
        and bool(n.get("logo") or n.get("image") or n.get("description"))
        for n in org_nodes
    )
    same_as = []
    for n in nodes:
        sa = n.get("sameAs")
        if isinstance(sa, list):
            same_as.extend(str(x) for x in sa if isinstance(x, str) and x.startswith("http"))
        elif isinstance(sa, str) and sa.startswith("http"):
            same_as.append(sa)

    has_contact_schema = any(
        bool(n.get("email") or n.get("telephone") or n.get("contactPoint"))
        for n in nodes
    )
    has_offer_schema = any(
        (isinstance(n.get("@type"), str) and n.get("@type") in ("Offer", "AggregateOffer", "PriceSpecification", "Product"))
        or (isinstance(n.get("@type"), list) and bool(set(n.get("@type")) & {"Offer", "AggregateOffer", "PriceSpecification", "Product"}))
        for n in nodes
    ) and any(
        ("price" in n or "lowPrice" in n or "offers" in n or "priceSpecification" in n)
        for n in nodes
    )

    return {
        "valid_blocks": len(blocks),
        "errors": errors,
        "types": unique_types,
        "org_nodes": len(org_nodes),
        "complete_org": complete_org,
        "same_as": sorted(set(same_as))[:15],
        "has_contact_schema": has_contact_schema,
        "has_offer_schema": has_offer_schema,
    }


def _parse_sitemap_xml(xml_text: str) -> dict:
    """Parse urlset or sitemapindex XML safely with stdlib ElementTree."""
    out = {"valid": False, "kind": None, "url_count": 0, "child_sitemaps": [], "lastmods": [], "error": None}
    if not xml_text or not xml_text.strip():
        out["error"] = "empty body"
        return out
    try:
        root = ET.fromstring(xml_text.strip())
    except ET.ParseError as exc:
        out["error"] = f"XML parse error: {str(exc)[:120]}"
        return out
    tag = root.tag.split("}", 1)[-1].lower()
    if tag not in ("urlset", "sitemapindex"):
        out["error"] = f"unexpected root element <{tag}>"
        return out
    out["valid"] = True
    out["kind"] = tag
    for child in root:
        ctag = child.tag.split("}", 1)[-1].lower()
        if tag == "urlset" and ctag == "url":
            out["url_count"] += 1
        elif tag == "sitemapindex" and ctag == "sitemap":
            loc = next((el.text.strip() for el in child if el.tag.split("}", 1)[-1].lower() == "loc" and el.text), None)
            if loc:
                out["child_sitemaps"].append(loc)
        for el in child:
            if el.tag.split("}", 1)[-1].lower() == "lastmod" and el.text:
                out["lastmods"].append(el.text.strip()[:32])
    return out


def _recent_lastmod(lastmods: list[str]) -> tuple[bool, Optional[str], Optional[int]]:
    now = _dt.datetime.now(_dt.timezone.utc).date()
    newest: Optional[_dt.date] = None
    for raw in lastmods[:200]:
        m = re.match(r"(\d{4}-\d{2}-\d{2})", raw)
        if not m:
            continue
        try:
            dt = _dt.date.fromisoformat(m.group(1))
        except ValueError:
            continue
        if newest is None or dt > newest:
            newest = dt
    if newest is None:
        return False, None, None
    age = (now - newest).days
    return age <= RECENT_DAYS_LIMIT, newest.isoformat(), age


def _probe_sitemap(fetcher: Fetcher, root: str, robots_sitemaps: list[str]) -> dict:
    candidates = list(dict.fromkeys(
        [urljoin(root + "/", s) for s in robots_sitemaps]
        + [root + "/sitemap.xml", root + "/sitemap_index.xml"]
    ))
    best: dict[str, Any] = {
        "checked_urls": [],
        "found_url": None,
        "valid_xml": False,
        "url_count": 0,
        "has_recent_lastmod": False,
        "newest_lastmod": None,
        "newest_age_days": None,
    }
    for url in candidates[:4]:
        rec = fetcher.get(url)
        best["checked_urls"].append({"url": url, "status": rec["status"]})
        if rec["status"] != 200 or _ctype(rec).startswith("text/html"):
            continue
        parsed = _parse_sitemap_xml(rec["text"])
        if not parsed["valid"]:
            continue
        best["found_url"] = url
        best["valid_xml"] = True
        all_lastmods = list(parsed["lastmods"])
        url_count = parsed["url_count"]
        if parsed["kind"] == "sitemapindex" and parsed["child_sitemaps"]:
            # Inspect up to 2 child sitemaps to count URLs and find lastmod dates.
            for child_url in parsed["child_sitemaps"][:2]:
                crec = fetcher.get(child_url)
                if crec["status"] == 200:
                    cparsed = _parse_sitemap_xml(crec["text"])
                    url_count += cparsed["url_count"]
                    all_lastmods.extend(cparsed["lastmods"])
            if url_count == 0:
                url_count = len(parsed["child_sitemaps"])
        best["url_count"] = url_count
        recent, newest, age = _recent_lastmod(all_lastmods)
        best["has_recent_lastmod"] = recent
        best["newest_lastmod"] = newest
        best["newest_age_days"] = age
        break
    return best


def _probe_dns_aid(fetcher: Fetcher, host: str) -> dict:
    """Query Cloudflare DoH JSON API for DNS-AID (_agents) records."""
    subdomains = [f"_index._agents.{host}", f"_a2a._agents.{host}", f"_mcp._agents.{host}",
                  f"_catalog._agents.{host}", f"_search._agents.{host}"]
    found = []
    errors = []
    for name in subdomains:
        for rtype, code in (("SVCB", 64), ("HTTPS", 65), ("TXT", 16)):
            if rtype in ("SVCB", "HTTPS") and name.startswith(("_catalog.", "_search.")):
                continue
            url = f"{DOH_ENDPOINT}?name={name}&type={rtype}"
            rec = fetcher.get(url, headers={"Accept": "application/dns-json"})
            if rec["error"] or rec["status"] != 200:
                errors.append(f"{name} {rtype}: {rec['error'] or rec['status']}")
                continue
            ok, payload, _ = _safe_json(rec["text"])
            if ok and isinstance(payload, dict) and payload.get("Status") == 0 and payload.get("Answer"):
                for ans in payload["Answer"][:5]:
                    found.append({"name": name, "type": rtype, "data": str(ans.get("data", ""))[:160]})
    return {
        "dns_aid_found": bool(found),
        "records": found,
        "ard_dns_found": any(r["name"].startswith(("_catalog.", "_search.")) for r in found),
        "errors": errors[:5],
    }


def _collect_shared_signals(
    fetcher: Fetcher,
    target_url: str,
    *,
    run_ua_probe: bool = True,
    run_dns: bool = True,
) -> dict:
    """Gather all raw HTTP, HTML, DNS, and well-known facts once."""
    url = _normalize_url(target_url)
    root = _site_root(url)
    parsed_url = urlparse(url)
    host = parsed_url.hostname or parsed_url.netloc

    # 1. Homepage (HTTPS + HTTP redirect check)
    page_rec = fetcher.get(url, headers={"User-Agent": BROWSER_UA})
    http_url = f"http://{parsed_url.netloc}{parsed_url.path or '/'}"
    http_rec = fetcher.get(http_url, headers={"User-Agent": BROWSER_UA}) if parsed_url.scheme == "https" else page_rec

    if page_rec["error"] or not page_rec["status"] or page_rec["status"] >= 400:
        return {"reachable": False, "url": url, "root": root, "host": host, "page_rec": page_rec}

    html = page_rec["text"]
    soup = _soup(html)
    words_no_js, visible_text = _visible_words(html)
    shell = js_shell_marker(html)
    final_url = page_rec["final_url"] or url

    # Metadata & Headings
    title = soup.title.get_text(" ", strip=True) if soup.title else ""
    desc_tag = soup.find("meta", attrs={"name": re.compile(r"^description$", re.I)})
    meta_desc = (desc_tag.get("content") or "").strip() if desc_tag else ""
    canon_tag = soup.find("link", attrs={"rel": lambda v: v and "canonical" in [x.lower() for x in (v if isinstance(v, list) else [v])]})
    canonical = (canon_tag.get("href") or "").strip() if canon_tag else ""

    h1_tags = [h.get_text(" ", strip=True) for h in soup.find_all("h1") if h.get_text(strip=True)]
    heading_levels = [int(h.name[1]) for h in soup.find_all(re.compile(r"^h[1-6]$", re.I))]
    heading_skips = sum(
        1 for i in range(1, len(heading_levels))
        if heading_levels[i] > heading_levels[i - 1] + 1
    )

    # Links: trust, pricing, contact, ecommerce signals
    anchors = soup.find_all("a", href=True)
    trust_hits = {k: [] for k in TRUST_PAGE_PATTERNS}
    pricing_links = []
    mailto_tel = []
    for a in anchors:
        href = (a.get("href") or "").strip()
        txt = a.get_text(" ", strip=True)
        low_href = href.lower()
        if low_href.startswith(("mailto:", "tel:")):
            mailto_tel.append(href[:80])
            continue
        combined = f"{href} {txt}"
        for key, pat in TRUST_PAGE_PATTERNS.items():
            if pat.search(combined) and len(trust_hits[key]) < 3:
                trust_hits[key].append(urljoin(final_url, href))
        if PRICING_LINK_RE.search(combined) and len(pricing_links) < 3:
            pricing_links.append(urljoin(final_url, href))

    jsonld = _extract_jsonld(soup)
    ecommerce_detected = bool(
        ECOMMERCE_SIGNAL_RE.search(html)
        or any(t in ("Product", "Offer", "Store", "OnlineStore") for t in jsonld["types"])
    )

    # Link headers & HTML link tags
    link_header_raw = page_rec["headers"].get("link", "")
    header_links = parse_link_header(link_header_raw)
    useful_header_links = [
        e for e in header_links
        if (set(e["rel"]) & AGENT_LINK_RELS) or ("llms" in e["uri"].lower())
    ]

    md_alt_links = [
        urljoin(final_url, t.get("href", ""))
        for t in soup.find_all("link")
        if "alternate" in [r.lower() for r in (t.get("rel") or [])]
        and "text/markdown" in (t.get("type") or "").lower()
        and t.get("href")
    ] + [
        urljoin(final_url, e["uri"]) for e in header_links
        if "alternate" in e["rel"] and "text/markdown" in e.get("type", "")
    ]
    ai_catalog_links = [
        urljoin(final_url, t.get("href", ""))
        for t in soup.find_all("link")
        if "ai-catalog" in [r.lower() for r in (t.get("rel") or [])] and t.get("href")
    ] + [urljoin(final_url, e["uri"]) for e in header_links if "ai-catalog" in e["rel"]]

    # Search for Agents meta tags
    agent_search_metas = {
        (m.get("name") or "").lower(): (m.get("content") or "").strip()
        for m in soup.find_all("meta", attrs={"name": re.compile(r"^agent:", re.I)})
        if m.get("content")
    }

    # WebMCP static inspection (forms + inline/same-origin scripts)
    forms = soup.find_all("form")
    annotated_forms = [f for f in forms if f.get("toolname") or f.get("tooldescription") or f.get("data-webmcp")]
    script_texts = [s.get_text() for s in soup.find_all("script") if not s.get("src")]
    origin = urlparse(final_url).netloc
    scanned_scripts = 0
    for s in soup.find_all("script", src=True):
        if scanned_scripts >= MAX_SCRIPTS:
            break
        src = urljoin(final_url, s["src"])
        if urlparse(src).netloc != origin:
            continue
        srec = fetcher.get(src)
        scanned_scripts += 1
        if srec["status"] == 200:
            script_texts.append(srec["text"])
    js_blob = "\n".join(script_texts)
    register_tool_calls = len(re.findall(r"\bregisterTool\s*\(", js_blob))
    webmcp = {
        "forms": len(forms),
        "annotated_forms": len(annotated_forms),
        "registerTool_calls": register_tool_calls,
        "document_modelContext": "document.modelContext" in js_blob,
        "navigator_modelContext": "navigator.modelContext" in js_blob,
        "exposed": bool(annotated_forms or register_tool_calls > 0 or "document.modelContext" in js_blob),
    }

    # 2. robots.txt
    robots_rec = fetcher.get(root + "/robots.txt")
    robots_ok = robots_rec["status"] == 200 and not _ctype(robots_rec).startswith("text/html")
    parsed_robots = parse_robots(robots_rec["text"]) if robots_ok else {"groups": [], "sitemap": [], "agentmap": [], "orphan_content_signal": []}
    bot_matrix = []
    for token, vendor, role in ISITAGENTREADY_BOTS:
        sel = select_group(parsed_robots, token)
        bot_matrix.append({
            "token": token,
            "vendor": vendor,
            "role": role,
            "group": sel["matched"],
            "allowed": is_allowed(sel["rules"], "/") if robots_ok else True,
            "content_signal": sel["content_signal"],
        })

    all_cs = [s for g in parsed_robots["groups"] for s in g["content_signal"]]
    if page_rec["headers"].get("content-signal"):
        all_cs.append(page_rec["headers"]["content-signal"])
    cs_issues = []
    for cs in all_cs + parsed_robots.get("orphan_content_signal", []):
        cs_issues.extend(parse_content_signal(cs)["issues"])

    # 3. Sitemap & real 404
    sitemap = _probe_sitemap(fetcher, root, parsed_robots.get("sitemap", []))
    probe_404 = fetcher.get(f"{root}/seo-audit-404-probe-{os.urandom(3).hex()}")

    # 4. llms.txt & Markdown negotiation
    llms_rec = fetcher.get(root + "/llms.txt")
    llms_eval = evaluate_llms_txt(
        llms_rec["status"],
        llms_rec["text"] if llms_rec["status"] else None,
        base_url=llms_rec.get("final_url") or root + "/llms.txt",
        content_type=_ctype(llms_rec),
    )
    llms_full_rec = fetcher.get(root + "/llms-full.txt")

    md_rec = fetcher.get(url, headers={"Accept": "text/markdown", "User-Agent": BROWSER_UA})
    md_ct = _ctype(md_rec)
    md_negotiated = md_rec["status"] == 200 and "text/markdown" in md_ct
    md_vary_accept = _vary_covers_accept((md_rec.get("headers") or {}).get("vary", ""))
    sib_path = parsed_url.path.rstrip("/") + ".md" if parsed_url.path.strip("/") else "/index.md"
    md_sib = fetcher.get(root + sib_path)
    md_sib_ok = md_sib["status"] == 200 and not _ctype(md_sib).startswith("text/html") and (
        "markdown" in _ctype(md_sib) or "text/plain" in _ctype(md_sib)
    )

    # 5. Well-known / Discovery / Auth / MCP / Skills / Commerce endpoints
    def probe_json(path: str, *, accept: Optional[str] = None) -> dict:
        hdrs = {"Accept": accept} if accept else None
        rec = fetcher.get(root + path, headers=hdrs)
        ct = _ctype(rec)
        soft404 = rec["status"] == 200 and ct.startswith("text/html")
        valid_json, obj, err = (False, None, None)
        if rec["status"] == 200 and not soft404:
            valid_json, obj, err = _safe_json(rec["text"])
        return {
            "url": root + path,
            "status": rec["status"],
            "content_type": ct,
            "soft_404": soft404,
            "valid_json": valid_json,
            "data": obj if isinstance(obj, dict) else None,
            "error": err or rec["error"],
            "headers": rec["headers"],
        }

    api_catalog = probe_json("/.well-known/api-catalog", accept="application/linkset+json, application/json")
    oauth_oidc = probe_json("/.well-known/openid-configuration")
    oauth_as = probe_json("/.well-known/oauth-authorization-server")
    oauth_pr = probe_json("/.well-known/oauth-protected-resource")
    web_bot_auth = probe_json("/.well-known/http-message-signatures-directory")

    auth_md_rec = fetcher.get(root + "/auth.md")
    auth_md_ok = (
        auth_md_rec["status"] == 200
        and not _ctype(auth_md_rec).startswith("text/html")
        and ("auth.md" in auth_md_rec["text"].lower() or "agent_auth" in auth_md_rec["text"].lower())
    )

    search_wk_rec = fetcher.get(root + "/.well-known/search")
    search_wk_ok = (
        search_wk_rec["status"] in (200, 405)
        and bool(search_wk_rec["headers"].get("accept-query") or "# search results for:" in search_wk_rec["text"].lower())
    )

    mcp_cards = [
        probe_json("/.well-known/mcp/server-card.json"),
        probe_json("/.well-known/mcp/server-cards.json"),
        probe_json("/.well-known/mcp.json"),
    ]
    a2a_cards = [
        probe_json("/.well-known/agent-card.json"),
        probe_json("/.well-known/agent.json"),
    ]
    agent_skills = probe_json("/.well-known/agent-skills/index.json")
    poppy = probe_json("/.well-known/poppy.json")

    ard_candidates = list(dict.fromkeys(
        [urljoin(root + "/", a) for a in parsed_robots.get("agentmap", [])]
        + ai_catalog_links
        + [root + "/.well-known/ai-catalog.json"]
    ))
    ard_rec = fetcher.get(ard_candidates[0])
    ard_soft404 = ard_rec["status"] == 200 and _ctype(ard_rec).startswith("text/html")
    ard_val = validate_ai_catalog(ard_rec["text"]) if ard_rec["status"] == 200 and not ard_soft404 else None

    # Commerce endpoints
    x402_hits = []
    for p in ("/api", "/", "/api/v1"):
        r = page_rec if p == "/" else fetcher.get(root + p)
        if r["status"] == 402 or any(k in r["headers"] for k in ("x-payment", "payment-required", "x-payment-response")):
            x402_hits.append(p)
    openapi_rec = probe_json("/openapi.json")
    if not openapi_rec["valid_json"]:
        openapi_rec = probe_json("/.well-known/openapi.json")
    mpp_ok = bool(openapi_rec["valid_json"] and ("payment" in json.dumps(openapi_rec["data"]).lower() or "mpp" in json.dumps(openapi_rec["data"]).lower()))
    ucp_rec = probe_json("/.well-known/ucp")
    acp_rec = probe_json("/.well-known/acp.json")

    # 6. UA Bot Detection Matrix (Hostinger "Not blocked by bot detection")
    ua_probe: dict[str, Any] = {"ran": False, "blocked": [], "rows": {}}
    if run_ua_probe:
        ua_probe["ran"] = True
        baseline_challenged = _is_challenged(page_rec)
        ua_probe["baseline_challenged"] = baseline_challenged
        for bot, ua in HOSTINGER_PROBE_UAS.items():
            brec = fetcher.get(url, headers={"User-Agent": ua})
            challenged = _is_challenged(brec) or (brec["status"] is None)
            ua_probe["rows"][bot] = {"status": brec["status"], "challenged": challenged, "error": brec["error"]}
            if not baseline_challenged and challenged:
                ua_probe["blocked"].append(bot)

    # 7. DNS-AID via DoH
    dns_aid = _probe_dns_aid(fetcher, host) if run_dns else {"skipped": True, "dns_aid_found": False, "ard_dns_found": False, "records": []}

    return {
        "reachable": True,
        "url": url,
        "final_url": final_url,
        "root": root,
        "host": host,
        "page": {
            "status": page_rec["status"],
            "hops": len(page_rec["hops"]),
            "http_to_https_hops": len(http_rec["hops"]) if http_rec is not page_rec else len(page_rec["hops"]),
            "http_ends_https": (http_rec.get("final_url") or "").startswith("https://"),
            "html_bytes": len(html.encode("utf-8", errors="replace")),
            "words_no_js": words_no_js,
            "est_tokens": max(1, len(visible_text) // 4),
            "js_shell": shell,
            "title": title[:160],
            "meta_description": meta_desc[:200],
            "canonical": canonical[:200],
            "h1_count": len(h1_tags),
            "heading_skips": heading_skips,
            "useful_header_links": useful_header_links,
            "raw_link_header": link_header_raw[:300],
            "trust_hits": trust_hits,
            "pricing_links": pricing_links,
            "mailto_tel": mailto_tel[:10],
            "ecommerce_detected": ecommerce_detected,
            "agent_search_metas": agent_search_metas,
            "www_authenticate": bool(page_rec["headers"].get("www-authenticate")),
        },
        "jsonld": jsonld,
        "robots": {
            "status": robots_rec["status"],
            "ok": robots_ok,
            "sitemaps": parsed_robots.get("sitemap", []),
            "agentmap": parsed_robots.get("agentmap", []),
            "bot_matrix": bot_matrix,
            "content_signals": all_cs,
            "content_signal_issues": cs_issues,
        },
        "sitemap": sitemap,
        "not_found": {"status": probe_404["status"], "real_404": bool(probe_404["status"] and 400 <= probe_404["status"] < 500)},
        "llms": {
            "status": llms_rec["status"],
            "served": llms_rec["status"] == 200 and not _ctype(llms_rec).startswith("text/html"),
            "full_status": llms_full_rec["status"],
            "eval": llms_eval,
        },
        "markdown": {
            "negotiated": md_negotiated,
            "status": md_rec["status"],
            "content_type": md_ct,
            "vary_accept": md_vary_accept,
            "x_markdown_tokens": (md_rec.get("headers") or {}).get("x-markdown-tokens"),
            "alternates": md_alt_links,
            "sibling_url": root + sib_path,
            "sibling_ok": md_sib_ok,
        },
        "webmcp": webmcp,
        "well_known": {
            "api_catalog": api_catalog,
            "oauth_oidc": oauth_oidc,
            "oauth_as": oauth_as,
            "oauth_pr": oauth_pr,
            "web_bot_auth": web_bot_auth,
            "auth_md_ok": auth_md_ok,
            "auth_md_status": auth_md_rec["status"],
            "search_wk_ok": search_wk_ok,
            "search_wk_status": search_wk_rec["status"],
            "mcp_cards": mcp_cards,
            "a2a_cards": a2a_cards,
            "agent_skills": agent_skills,
            "poppy": poppy,
            "ard_url": ard_candidates[0],
            "ard_status": ard_rec["status"],
            "ard_soft404": ard_soft404,
            "ard_val": ard_val,
        },
        "commerce": {
            "x402_hits": x402_hits,
            "mpp_ok": mpp_ok,
            "ucp": ucp_rec,
            "acp": acp_rec,
        },
        "ua_probe": ua_probe,
        "dns_aid": dns_aid,
    }


# --------------------------------------------------------------------------- Hostinger evaluator (26 checks = 100 pts)


def _h_check(
    cid: str,
    theme: str,
    title: str,
    max_pts: float,
    earned_pts: float,
    status: str,
    found: str,
    how_to_fix: Optional[str] = None,
    prompt: Optional[str] = None,
) -> dict:
    return {
        "id": cid,
        "theme": theme,
        "title": title,
        "max_points": max_pts,
        "points": round(earned_pts, 2),
        "status": status,  # pass | partial | fail | not_checked
        "what_we_found": found,
        "how_to_fix": how_to_fix,
        "copy_prompt": prompt,
    }


def evaluate_hostinger(sig: dict) -> dict:
    """Compute Hostinger AI Visibility Checker 26-check, 6-theme, 100-pt score."""
    p = sig["page"]
    r = sig["robots"]
    sm = sig["sitemap"]
    j = sig["jsonld"]
    ll = sig["llms"]
    md = sig["markdown"]
    wk = sig["well_known"]
    wm = sig["webmcp"]
    ua = sig["ua_probe"]

    checks: list[dict] = []

    # 1. Discovery (17 pts)
    checks.append(_h_check(
        "sitemap_urls", "Discovery", "Sitemap lists URLs", 5,
        5 if (sm["valid_xml"] and sm["url_count"] > 0) else (2 if sm["valid_xml"] else 0),
        "pass" if (sm["valid_xml"] and sm["url_count"] > 0) else ("partial" if sm["valid_xml"] else "fail"),
        f"Valid XML sitemap at {sm['found_url']} ({sm['url_count']} URLs)" if sm["valid_xml"] else "No valid XML sitemap found.",
        None if (sm["valid_xml"] and sm["url_count"] > 0) else "Publish a valid XML sitemap at /sitemap.xml listing indexable canonical URLs.",
        None if (sm["valid_xml"] and sm["url_count"] > 0) else f"Generate an XML sitemap at {sig['root']}/sitemap.xml listing all canonical URLs with ISO <lastmod> dates.",
    ))
    checks.append(_h_check(
        "sitemap_in_robots", "Discovery", "Sitemap declared in robots.txt", 3,
        3 if r["sitemaps"] else 0,
        "pass" if r["sitemaps"] else "fail",
        f"Declared: {', '.join(r['sitemaps'][:3])}" if r["sitemaps"] else "No Sitemap: directive in robots.txt.",
        None if r["sitemaps"] else "Add `Sitemap: <your-sitemap-url>` to /robots.txt.",
        None if r["sitemaps"] else f"Add `Sitemap: {sig['root']}/sitemap.xml` to robots.txt.",
    ))
    checks.append(_h_check(
        "sitemap_lastmod", "Discovery", "Recent lastmod dates", 3,
        3 if sm["has_recent_lastmod"] else 0,
        "pass" if sm["has_recent_lastmod"] else ("not_checked" if not sm["valid_xml"] else "fail"),
        f"Newest <lastmod>: {sm['newest_lastmod']} ({sm['newest_age_days']}d ago)" if sm["newest_lastmod"] else "No <lastmod> timestamps found in sitemap.",
        None if sm["has_recent_lastmod"] else "Include accurate ISO 8601 <lastmod> timestamps in your XML sitemap.",
        None if sm["has_recent_lastmod"] else "Update sitemap generation to emit accurate <lastmod> dates (YYYY-MM-DD) when pages change.",
    ))
    checks.append(_h_check(
        "real_404", "Discovery", "Real 404 for missing pages", 3,
        3 if sig["not_found"]["real_404"] else 0,
        "pass" if sig["not_found"]["real_404"] else "fail",
        f"Unknown URL returned HTTP {sig['not_found']['status']}",
        None if sig["not_found"]["real_404"] else "Return HTTP 404 (not 200 soft-404) for non-existent paths.",
        None if sig["not_found"]["real_404"] else "Configure server/router catch-all routes to return HTTP 404 status for unknown URLs instead of 200 HTML.",
    ))
    clean_https = sig["final_url"].startswith("https://") and p["http_ends_https"] and p["http_to_https_hops"] <= 1
    checks.append(_h_check(
        "clean_https", "Discovery", "Clean HTTPS homepage (single-hop redirect)", 2,
        2 if clean_https else (1 if sig["final_url"].startswith("https://") else 0),
        "pass" if clean_https else ("partial" if sig["final_url"].startswith("https://") else "fail"),
        f"Final URL: {sig['final_url']} (HTTP->HTTPS hops: {p['http_to_https_hops']})",
        None if clean_https else "Serve homepage over HTTPS with at most a single 301/308 redirect from HTTP.",
        None if clean_https else "Consolidate redirect chains so http:// redirects directly to your canonical https:// URL in 1 hop.",
    ))
    checks.append(_h_check(
        "link_headers", "Discovery", "Link headers", 1,
        1 if p["useful_header_links"] else 0,
        "pass" if p["useful_header_links"] else "fail",
        f"{len(p['useful_header_links'])} agent-relevant Link header relation(s)" if p["useful_header_links"] else "No RFC 8288 agent Link headers on homepage.",
        None if p["useful_header_links"] else "Expose HTTP Link headers on / pointing to /llms.txt, Markdown alternates, or /.well-known/api-catalog.",
        None if p["useful_header_links"] else 'Add HTTP response header `Link: </llms.txt>; rel="alternate"; type="text/plain"` (and `</.well-known/api-catalog>; rel="api-catalog"` if applicable).',
    ))

    # 2. Access (20 pts)
    checks.append(_h_check(
        "robots_present", "Access", "robots.txt present and parseable", 4,
        4 if r["ok"] else 0,
        "pass" if r["ok"] else "fail",
        f"/robots.txt HTTP {r['status']}" if r["ok"] else f"/robots.txt unavailable (HTTP {r['status']})",
        None if r["ok"] else "Publish a valid UTF-8 text/plain /robots.txt file.",
        None if r["ok"] else "Create /robots.txt with explicit User-agent rules and Sitemap pointer.",
    ))
    search_bots = [b for b in r["bot_matrix"] if b["role"] in ("search", "user") and b["token"] in ("OAI-SearchBot", "ChatGPT-User", "Claude-SearchBot", "PerplexityBot")]
    train_bots = [b for b in r["bot_matrix"] if b["token"] in ("GPTBot", "ClaudeBot", "CCBot", "Google-Extended")]
    search_blocked = [b["token"] for b in search_bots if not b["allowed"]]
    train_blocked = [b["token"] for b in train_bots if not b["allowed"]]
    if not r["ok"]:
        crawl_pts, crawl_st = 7, "pass"
        crawl_msg = "No robots.txt; AI crawlers are unrestricted by default."
    elif not search_blocked and not train_blocked:
        crawl_pts, crawl_st = 7, "pass"
        crawl_msg = "All checked AI search and training crawlers are allowed."
    elif not search_blocked:
        crawl_pts, crawl_st = 4, "partial"
        crawl_msg = f"AI search bots allowed; training crawlers blocked: {', '.join(train_blocked)}."
    else:
        crawl_pts, crawl_st = 0, "fail"
        crawl_msg = f"AI search crawlers blocked: {', '.join(search_blocked)}."
    checks.append(_h_check(
        "ai_crawlers_allowed", "Access", "AI crawlers not blocked", 7,
        crawl_pts, crawl_st, crawl_msg,
        None if crawl_st == "pass" else "Allow OAI-SearchBot, Claude-SearchBot, and PerplexityBot in robots.txt for AI search citability; decide training bots (GPTBot, ClaudeBot, Google-Extended) by licensing policy.",
        None if crawl_st == "pass" else "Update robots.txt to add `User-agent: OAI-SearchBot`, `Claude-SearchBot`, and `PerplexityBot` with `Allow: /`.",
    ))

    if not ua["ran"]:
        checks.append(_h_check(
            "not_blocked_by_bot_detection", "Access", "Not blocked by bot detection", 6,
            0, "not_checked",
            "Skipped (--no-ua-probe). Run without --no-ua-probe on authorized targets.",
        ))
    elif ua.get("baseline_challenged"):
        checks.append(_h_check(
            "not_blocked_by_bot_detection", "Access", "Not blocked by bot detection", 6,
            0, "fail",
            "Even the browser baseline received a WAF/challenge or 4xx/5xx response.",
            "Ensure public pages are not gated behind Cloudflare Turnstile, CAPTCHA, or WAF challenges.",
            "Allow verified AI crawlers and public GET requests through your WAF without interstitial challenges on content pages.",
        ))
    else:
        blocked_uas = ua["blocked"]
        if not blocked_uas:
            bd_pts, bd_st = 6, "pass"
            bd_msg = f"All {len(ua['rows'])} tested AI user-agents received HTTP 200 without challenge."
        elif len(blocked_uas) < len(ua["rows"]):
            bd_pts, bd_st = 3, "partial"
            bd_msg = f"Unverified UA probes challenged/blocked for: {', '.join(blocked_uas)}."
        else:
            bd_pts, bd_st = 0, "fail"
            bd_msg = f"All tested AI user-agents challenged/blocked: {', '.join(blocked_uas)}."
        checks.append(_h_check(
            "not_blocked_by_bot_detection", "Access", "Not blocked by bot detection", 6,
            bd_pts, bd_st, bd_msg,
            None if bd_st == "pass" else "Verify WAF/CDN bot-fight rules allow verified AI search bots (IP/Web Bot Auth) without CAPTCHA interstitials.",
            None if bd_st == "pass" else "Check WAF logs and whitelist verified AI crawler signatures/IPs (OAI-SearchBot, PerplexityBot, Claude-SearchBot).",
        ))

    cs_ok = bool(r["content_signals"]) and not r["content_signal_issues"]
    checks.append(_h_check(
        "content_signals_declared", "Access", "Content Signals declared", 3,
        3 if cs_ok else (1.5 if r["content_signals"] else 0),
        "pass" if cs_ok else ("partial" if r["content_signals"] else "fail"),
        f"Content-Signal: {'; '.join(r['content_signals'][:3])}" if r["content_signals"] else "No Content-Signal directive found in robots.txt or headers.",
        None if cs_ok else "Add a Content-Signal line to robots.txt user-agent groups (e.g. search=yes, ai-input=yes, ai-train=no).",
        None if cs_ok else "Add `Content-Signal: search=yes, ai-input=yes, ai-train=no` inside your User-agent groups in robots.txt.",
    ))

    # 3. Readability (20 pts)
    if p["words_no_js"] >= 150 and not p["js_shell"]:
        js_pts, js_st = 8, "pass"
    elif p["words_no_js"] >= 50 and not p["js_shell"]:
        js_pts, js_st = 4, "partial"
    else:
        js_pts, js_st = 0, "fail"
    checks.append(_h_check(
        "readable_without_js", "Readability", "Content readable without JavaScript", 8,
        js_pts, js_st,
        f"{p['words_no_js']} visible words in raw HTML (js_shell={p['js_shell']}).",
        None if js_st == "pass" else "Server-side render (SSR) or pre-render primary page content into HTML so non-JS AI crawlers can read it.",
        None if js_st == "pass" else "Enable SSR/SSG for primary content and verify raw `curl` output includes full body copy without JS execution.",
    ))
    token_ok = p["html_bytes"] <= 1_500_000 and p["est_tokens"] <= 40_000
    checks.append(_h_check(
        "reasonable_token_budget", "Readability", "Reasonable token budget", 3,
        3 if token_ok else 1,
        "pass" if token_ok else "partial",
        f"Raw HTML {p['html_bytes'] // 1024} KB (~{p['est_tokens']} visible text tokens).",
        None if token_ok else "Trim oversized inline scripts/SVGs and keep raw HTML compact for LLM context budgets.",
        None if token_ok else "Externalize inline CSS/JS blobs and reduce DOM size so the page stays well under 1.5 MB HTML / 40k tokens.",
    ))
    meta_pts = (1.0 if p["title"] else 0) + (1.5 if p["meta_description"] else 0) + (1.5 if p["canonical"] else 0)
    meta_st = "pass" if meta_pts == 4.0 else ("partial" if meta_pts > 0 else "fail")
    checks.append(_h_check(
        "meta_essentials", "Readability", "Title, meta description and canonical", 4,
        meta_pts, meta_st,
        f"title={'yes' if p['title'] else 'no'}, description={'yes' if p['meta_description'] else 'no'}, canonical={'yes' if p['canonical'] else 'no'}.",
        None if meta_st == "pass" else "Add missing <title>, <meta name=\"description\">, and self-referencing <link rel=\"canonical\">.",
        None if meta_st == "pass" else "Ensure <head> includes a unique <title>, <meta name=\"description\">, and <link rel=\"canonical\">.",
    ))
    if p["h1_count"] == 1 and p["heading_skips"] == 0:
        hd_pts, hd_st = 3, "pass"
    elif p["h1_count"] >= 1:
        hd_pts, hd_st = 1.5, "partial"
    else:
        hd_pts, hd_st = 0, "fail"
    checks.append(_h_check(
        "heading_hierarchy", "Readability", "Clear heading hierarchy", 3,
        hd_pts, hd_st,
        f"H1 count: {p['h1_count']}, heading level skips: {p['heading_skips']}.",
        None if hd_st == "pass" else "Use a single <h1> and sequential <h2>/<h3> sections without skipping heading levels.",
        None if hd_st == "pass" else "Refactor headings so there is one descriptive <h1> followed by logical <h2> and <h3> levels.",
    ))
    md_ok = md["negotiated"] or bool(md["alternates"]) or md["sibling_ok"]
    checks.append(_h_check(
        "markdown_on_request", "Readability", "Markdown served on request", 2,
        2 if md_ok else 0,
        "pass" if md_ok else "fail",
        (f"Markdown available (negotiated={md['negotiated']}, vary_accept={md['vary_accept']}, sibling={md['sibling_ok']})."
         if md_ok else "No text/markdown response on Accept: text/markdown, no alternate link, and no .md sibling."),
        None if md_ok else "Serve clean Markdown when requested with `Accept: text/markdown` (with `Vary: Accept`) or publish `.md` equivalents.",
        None if md_ok else "Configure your server/CDN (or Cloudflare Markdown for Agents) to return `Content-Type: text/markdown` and `Vary: Accept` when `Accept: text/markdown` is sent.",
    ))

    # 4. Understanding (21 pts)
    checks.append(_h_check(
        "jsonld_present", "Understanding", "JSON-LD present", 6,
        6 if j["valid_blocks"] > 0 else 0,
        "pass" if j["valid_blocks"] > 0 else "fail",
        f"{j['valid_blocks']} valid JSON-LD block(s), types: {', '.join(j['types']) or 'none'}." if j["valid_blocks"] else "No valid JSON-LD structured data found.",
        None if j["valid_blocks"] > 0 else "Add Schema.org JSON-LD markup in <script type=\"application/ld+json\">.",
        None if j["valid_blocks"] > 0 else "Generate valid Schema.org JSON-LD (@graph with Organization, WebSite, and WebPage) in <head>.",
    ))
    checks.append(_h_check(
        "org_or_localbusiness_schema", "Understanding", "Complete Organization or LocalBusiness schema", 4,
        4 if j["complete_org"] else (2 if j["org_nodes"] > 0 else 0),
        "pass" if j["complete_org"] else ("partial" if j["org_nodes"] > 0 else "fail"),
        ("Complete Organization/LocalBusiness schema detected." if j["complete_org"]
         else "Partial Organization/LocalBusiness schema (missing url/logo/description)." if j["org_nodes"] > 0
         else "No Organization or LocalBusiness schema found."),
        None if j["complete_org"] else "Include Organization or LocalBusiness schema with name, url, logo, and description.",
        None if j["complete_org"] else "Add a complete Schema.org Organization (or LocalBusiness) JSON-LD node with name, url, logo, description, and contactPoint.",
    ))
    checks.append(_h_check(
        "sameas_links", "Understanding", "sameAs links", 2,
        2 if j["same_as"] else 0,
        "pass" if j["same_as"] else "fail",
        f"{len(j['same_as'])} sameAs profile link(s)" if j["same_as"] else "No sameAs links in JSON-LD.",
        None if j["same_as"] else "Add `sameAs` URLs in Organization schema linking to official LinkedIn, Wikipedia/Wikidata, YouTube, X, or GitHub profiles.",
        None if j["same_as"] else 'Add `"sameAs": ["https://www.linkedin.com/company/...", "https://x.com/..."]` to your Organization JSON-LD.',
    ))
    checks.append(_h_check(
        "several_schema_types", "Understanding", "Several schema types", 2,
        2 if len(j["types"]) >= 2 else 0,
        "pass" if len(j["types"]) >= 2 else "fail",
        f"{len(j['types'])} distinct schema type(s): {', '.join(j['types'][:8]) or 'none'}.",
        None if len(j["types"]) >= 2 else "Combine multiple complementary Schema.org types (e.g., Organization + WebSite + BreadcrumbList/Product/Service).",
        None if len(j["types"]) >= 2 else "Expand JSON-LD @graph to include Organization, WebSite, WebPage, and page-specific types (Service, Product, or Article).",
    ))
    checks.append(_h_check(
        "llms_txt_served", "Understanding", "llms.txt served", 4,
        4 if ll["served"] else 0,
        "pass" if ll["served"] else "fail",
        f"/llms.txt served (HTTP {ll['status']})." if ll["served"] else f"/llms.txt not served (HTTP {ll['status']}).",
        None if ll["served"] else "Optionally publish /llms.txt as a concise Markdown index for LLMs (note: Google Search ignores it).",
        None if ll["served"] else f"Create {sig['root']}/llms.txt starting with `# Brand Name`, `> 1-sentence summary`, and `## Key Pages` Markdown links.",
    ))
    if not ll["served"]:
        checks.append(_h_check(
            "llms_txt_well_formed", "Understanding", "llms.txt well-formed", 3,
            0, "not_checked",
            "Not checked because /llms.txt is not served.",
        ))
    else:
        ev = ll["eval"]
        well_formed = ev["lighthouse"] == "pass" and not ev["notes"]
        checks.append(_h_check(
            "llms_txt_well_formed", "Understanding", "llms.txt well-formed", 3,
            3 if well_formed else (1.5 if ev["lighthouse"] == "pass" else 0),
            "pass" if well_formed else ("partial" if ev["lighthouse"] == "pass" else "fail"),
            "Meets H1, blockquote summary, H2 sections, and Markdown link format." if well_formed else "; ".join(ev["errors"] + ev["notes"])[:180],
            None if well_formed else "Ensure /llms.txt begins with `# Title`, `> Summary`, `## Sections`, and `- [Page](url): note` bullets.",
            None if well_formed else "Fix /llms.txt structure to include H1 title, `>` summary blockquote, H2 groupings, and full HTTPS `[Title](URL): description` links.",
        ))

    # 5. Trust (12 pts)
    found_trust = [k for k, v in p["trust_hits"].items() if v]
    trust_pts = 4 if len(found_trust) == 3 else (2.5 if len(found_trust) == 2 else (1.0 if len(found_trust) == 1 else 0))
    trust_st = "pass" if len(found_trust) == 3 else ("partial" if found_trust else "fail")
    missing_trust = [k for k in ("about", "contact", "legal") if k not in found_trust]
    checks.append(_h_check(
        "trust_pages_linked", "Trust", "About, contact and legal pages linked", 4,
        trust_pts, trust_st,
        f"Linked: {', '.join(found_trust) or 'none'}; missing: {', '.join(missing_trust) or 'none'}.",
        None if trust_st == "pass" else f"Link {', '.join(missing_trust)} page(s) directly in homepage navigation or footer.",
        None if trust_st == "pass" else f"Add clear HTML anchor links in your header/footer to your {', '.join(missing_trust)} page(s).",
    ))
    contact_ok = bool(p["mailto_tel"] or j["has_contact_schema"])
    checks.append(_h_check(
        "machine_readable_contact", "Trust", "Machine-readable contact details", 4,
        4 if contact_ok else 0,
        "pass" if contact_ok else "fail",
        f"mailto/tel links: {len(p['mailto_tel'])}, JSON-LD contactPoint/email/tel: {j['has_contact_schema']}." if contact_ok else "No mailto:/tel: links or JSON-LD contactPoint/email/telephone found.",
        None if contact_ok else "Expose machine-readable email (`mailto:`), phone (`tel:`), and Schema.org `contactPoint` in JSON-LD.",
        None if contact_ok else "Add `<a href=\"mailto:...\">` / `<a href=\"tel:...\">` links and `contactPoint` to your Organization JSON-LD.",
    ))
    price_ok = bool(p["pricing_links"] or j["has_offer_schema"])
    checks.append(_h_check(
        "prices_reachable", "Trust", "Prices reachable without JavaScript or login", 4,
        4 if price_ok else 0,
        "pass" if price_ok else "fail",
        f"Pricing/shop links: {len(p['pricing_links'])}, Offer/Product price schema: {j['has_offer_schema']}." if price_ok else "No public pricing/plans link or Offer/Product price schema detected.",
        None if price_ok else "Link a public pricing/plans page in raw HTML or add Schema.org Offer/PriceSpecification markup (if commercial).",
        None if price_ok else "Publish a public /pricing (or /services) link in HTML and include Schema.org Offer pricing where applicable.",
    ))

    # 6. Actions (10 pts)
    checks.append(_h_check(
        "webmcp_exposed", "Actions", "WebMCP tools exposed", 6,
        6 if wm["exposed"] else 0,
        "pass" if wm["exposed"] else "fail",
        f"WebMCP signals: annotated_forms={wm['annotated_forms']}, registerTool_calls={wm['registerTool_calls']}.",
        None if wm["exposed"] else "Optional enhancement for interactive forms: expose WebMCP `document.modelContext.registerTool()` or form `toolname`/`tooldescription`.",
        None if wm["exposed"] else "Annotate safe interactive forms with `toolname` / `tooldescription` or register imperative tools via `document.modelContext.registerTool()`.",
    ))
    mcp_found = [c["url"] for c in wk["mcp_cards"] if c["valid_json"]]
    ard_has_mcp = bool(wk["ard_val"] and not wk["ard_val"]["errors"] and wk["ard_val"]["entries"] > 0)
    mcp_ok = bool(mcp_found or ard_has_mcp)
    checks.append(_h_check(
        "mcp_server_card", "Actions", "MCP Server Card published", 4,
        4 if mcp_ok else 0,
        "pass" if mcp_ok else "fail",
        f"Found: {', '.join(mcp_found)}" if mcp_found else ("Valid ARD ai-catalog.json detected." if ard_has_mcp else "No /.well-known/mcp/server-card.json or ARD ai-catalog.json found."),
        None if mcp_ok else "Publish /.well-known/mcp/server-card.json (or /.well-known/ai-catalog.json) if your site exposes MCP tools.",
        None if mcp_ok else f"Publish a valid MCP Server Card JSON at {sig['root']}/.well-known/mcp/server-card.json describing server capabilities and transport.",
    ))

    themes_order = ["Discovery", "Access", "Readability", "Understanding", "Trust", "Actions"]
    themes = {}
    for t in themes_order:
        items = [c for c in checks if c["theme"] == t]
        earned = round(sum(c["points"] for c in items), 2)
        possible = round(sum(c["max_points"] for c in items), 2)
        themes[t] = {"score": earned, "max": possible}

    total_score = round(sum(c["points"] for c in checks))
    if total_score >= 90:
        grade, label = "A", "Agent-ready"
    elif total_score >= 75:
        grade, label = "B", "Mostly agent-ready"
    elif total_score >= 55:
        grade, label = "C", "Partially agent-ready"
    elif total_score >= 35:
        grade, label = "D", "Not agent-ready yet"
    else:
        grade, label = "F", "Blocked or unreadable for AI agents"

    return {
        "methodology": "Hostinger AI Visibility Checker (local implementation, 26 checks / 6 themes)",
        "score": total_score,
        "max_score": 100,
        "grade": f"Grade {grade}",
        "label": label,
        "themes": themes,
        "checks": checks,
    }


# --------------------------------------------------------------------------- IsItAgentReady evaluator (23 checks)


PRESET_CHECKS = {
    "content": {
        "robots_txt", "sitemap", "link_headers", "dns_aid",
        "markdown_negotiation", "search_for_agents",
        "ai_bot_rules", "content_signals",
    },
    "api": {
        "robots_txt", "sitemap", "link_headers", "dns_aid",
        "markdown_negotiation", "search_for_agents",
        "ai_bot_rules", "content_signals", "web_bot_auth",
        "api_catalog", "oauth_discovery", "oauth_protected_resource", "auth_md",
        "mcp_server_card", "agent_skills", "webmcp", "ard_manifest", "poppy",
    },
    "all": {
        "robots_txt", "sitemap", "link_headers", "dns_aid",
        "markdown_negotiation", "search_for_agents",
        "ai_bot_rules", "content_signals", "web_bot_auth",
        "api_catalog", "oauth_discovery", "oauth_protected_resource", "auth_md",
        "mcp_server_card", "agent_skills", "webmcp", "ard_manifest", "poppy",
        "x402", "mpp", "ucp", "acp",
    },
}


def _c_check(
    cid: str,
    category: str,
    title: str,
    status: str,
    optional: bool,
    detail: str,
    how_to: Optional[str] = None,
    prompt: Optional[str] = None,
) -> dict:
    return {
        "id": cid,
        "category": category,
        "title": title,
        "status": status,  # pass | fail | not_applicable | not_checked
        "optional": optional,
        "detail": detail,
        "how_to_implement": how_to,
        "copy_prompt": prompt,
    }


def evaluate_isitagentready(
    sig: dict,
    *,
    preset: str = "all",
    include_a2a: bool = False,
    include_commerce: bool = False,
) -> dict:
    """Compute Cloudflare IsItAgentReady 23-check score and Level 1-5 badge."""
    enabled = set(PRESET_CHECKS.get(preset, PRESET_CHECKS["all"]))
    if include_a2a:
        enabled.add("a2a_agent_card")

    p = sig["page"]
    r = sig["robots"]
    sm = sig["sitemap"]
    md = sig["markdown"]
    wk = sig["well_known"]
    wm = sig["webmcp"]
    com = sig["commerce"]
    dns = sig["dns_aid"]

    checks: list[dict] = []

    def want(cid: str) -> bool:
        return cid in enabled

    # 1. Discoverability (4)
    if want("robots_txt"):
        checks.append(_c_check(
            "robots_txt", "Discoverability", "robots.txt",
            "pass" if r["ok"] else "fail", False,
            f"GET /robots.txt -> HTTP {r['status']}" if r["ok"] else f"Missing or non-text /robots.txt (HTTP {r['status']}).",
            None if r["ok"] else "Serve /robots.txt as text/plain (HTTP 200) with RFC 9309 User-agent directives.",
            None if r["ok"] else f"Create {sig['root']}/robots.txt with User-agent directives and Sitemap reference.",
        ))
    if want("sitemap"):
        sm_ok = sm["valid_xml"] and (bool(r["sitemaps"]) or sm["url_count"] > 0)
        checks.append(_c_check(
            "sitemap", "Discoverability", "Sitemap",
            "pass" if sm_ok else "fail", False,
            f"Valid XML sitemap ({sm['found_url']}, {sm['url_count']} URLs)" if sm_ok else "No valid XML sitemap found or referenced.",
            None if sm_ok else "Publish a valid XML sitemap and declare `Sitemap:` in /robots.txt.",
            None if sm_ok else f"Publish {sig['root']}/sitemap.xml and declare it in /robots.txt.",
        ))
    if want("link_headers"):
        lh_ok = bool(p["useful_header_links"])
        checks.append(_c_check(
            "link_headers", "Discoverability", "Link headers",
            "pass" if lh_ok else "fail", False,
            f"{len(p['useful_header_links'])} agent Link header relation(s) on GET /" if lh_ok else "No agent-relevant RFC 8288 Link headers on GET /.",
            None if lh_ok else "Return HTTP Link headers on / pointing to api-catalog, service-desc, describedby, or Markdown alternates.",
            None if lh_ok else 'Add `Link: </.well-known/api-catalog>; rel="api-catalog", </llms.txt>; rel="describedby"` to / responses.',
        ))
    if want("dns_aid"):
        if dns.get("skipped"):
            checks.append(_c_check(
                "dns_aid", "Discoverability", "DNS for AI Discovery (DNS-AID)",
                "not_checked", True, "Skipped (--no-dns).",
            ))
        else:
            checks.append(_c_check(
                "dns_aid", "Discoverability", "DNS for AI Discovery (DNS-AID)",
                "pass" if dns["dns_aid_found"] else "fail", False,
                f"{len(dns['records'])} _agents.{sig['host']} record(s) found." if dns["dns_aid_found"] else f"No SVCB/HTTPS/TXT records at _index._agents.{sig['host']}, _a2a._agents.{sig['host']}, or _mcp._agents.{sig['host']}.",
                None if dns["dns_aid_found"] else "Publish SVCB/HTTPS/TXT records under _index._agents.<host> per draft-mozleywilliams-dnsop-dnsaid.",
                None if dns["dns_aid_found"] else f"Publish DNS-AID SVCB or TXT records at _index._agents.{sig['host']} if exposing agent endpoints via DNS.",
            ))

    # 2. Content Accessibility (2)
    if want("markdown_negotiation"):
        checks.append(_c_check(
            "markdown_negotiation", "Content", "Markdown negotiation",
            "pass" if md["negotiated"] else "fail", False,
            (f"Accept: text/markdown -> HTTP 200 ({md['content_type']}), vary_accept={md['vary_accept']}"
             if md["negotiated"] else f"Accept: text/markdown returned {md['content_type'] or 'non-markdown'} (HTTP {md['status']})."),
            None if md["negotiated"] else "Respond with Content-Type: text/markdown and Vary: Accept when requests include Accept: text/markdown.",
            None if md["negotiated"] else "Enable Markdown content negotiation (Accept: text/markdown + Vary: Accept) at your CDN/origin.",
        ))
    if want("search_for_agents"):
        s4a_ok = bool(p["agent_search_metas"] or wk["search_wk_ok"])
        checks.append(_c_check(
            "search_for_agents", "Content", "Search for Agents",
            "pass" if s4a_ok else "fail", True,
            f"meta={list(p['agent_search_metas'].keys())}, well-known/search={wk['search_wk_status']}" if s4a_ok else "No <meta name=\"agent:endpoint\"> or /.well-known/search endpoint.",
            None if s4a_ok else "Optional: add <meta name=\"agent:endpoint\"> or /.well-known/search with Accept-Query support.",
        ))

    # 3. Bot Access Control (3)
    if want("ai_bot_rules"):
        explicit_bots = [b for b in r["bot_matrix"] if b["group"] == "named"]
        blocked_search = [b["token"] for b in r["bot_matrix"] if b["role"] == "search" and not b["allowed"]]
        bot_ok = r["ok"] and not blocked_search
        checks.append(_c_check(
            "ai_bot_rules", "Bot Access Control", "AI bot rules",
            "pass" if bot_ok else "fail", False,
            (f"robots.txt parsed; {len(explicit_bots)} explicit AI bot group(s); 0 search bots blocked."
             if bot_ok else f"robots.txt missing or blocks AI search bots: {', '.join(blocked_search) or 'robots unreachable'}."),
            None if bot_ok else "Publish robots.txt with explicit rules for AI crawlers (GPTBot, OAI-SearchBot, ClaudeBot, PerplexityBot, etc.).",
            None if bot_ok else "Add explicit AI bot rules in /robots.txt allowing search citability bots.",
        ))
    if want("content_signals"):
        cs_ok = bool(r["content_signals"]) and not r["content_signal_issues"]
        checks.append(_c_check(
            "content_signals", "Bot Access Control", "Content Signals",
            "pass" if cs_ok else "fail", False,
            f"Content-Signal: {'; '.join(r['content_signals'][:3])}" if cs_ok else "No valid Content-Signal directive in robots.txt or headers.",
            None if cs_ok else "Add `Content-Signal: ai-train=no, search=yes, ai-input=yes` in /robots.txt.",
            None if cs_ok else "Add `Content-Signal: search=yes, ai-input=yes, ai-train=no` to /robots.txt.",
        ))
    if want("web_bot_auth"):
        wba = wk["web_bot_auth"]
        wba_status = "pass" if wba["valid_json"] else ("fail" if wba["status"] == 200 else "not_applicable")
        checks.append(_c_check(
            "web_bot_auth", "Bot Access Control", "Web Bot Auth",
            wba_status, True,
            f"/.well-known/http-message-signatures-directory -> HTTP {wba['status']}",
            None if wba_status != "fail" else "Serve valid JSON JWKS directory at /.well-known/http-message-signatures-directory.",
        ))

    # 4. API, Auth, MCP & Skill Discovery (10)
    if want("api_catalog"):
        ac = wk["api_catalog"]
        ac_ok = ac["valid_json"] and isinstance(ac["data"], dict) and isinstance(ac["data"].get("linkset"), list)
        checks.append(_c_check(
            "api_catalog", "API, Auth, MCP & Skill Discovery", "API Catalog",
            "pass" if ac_ok else "fail", False,
            f"/.well-known/api-catalog valid RFC 9727 linkset ({len(ac['data'].get('linkset', []))} entries)" if ac_ok else f"/.well-known/api-catalog missing or invalid (HTTP {ac['status']}).",
            None if ac_ok else "Publish an RFC 9727 application/linkset+json catalog at /.well-known/api-catalog.",
            None if ac_ok else f"Create {sig['root']}/.well-known/api-catalog returning RFC 9727 linkset JSON describing your APIs.",
        ))
    if want("oauth_discovery"):
        oa_ok = wk["oauth_oidc"]["valid_json"] or wk["oauth_as"]["valid_json"]
        checks.append(_c_check(
            "oauth_discovery", "API, Auth, MCP & Skill Discovery", "OAuth / OIDC discovery",
            "pass" if oa_ok else "fail", True,
            f"openid-config={wk['oauth_oidc']['status']}, oauth-as={wk['oauth_as']['status']}",
        ))
    if want("oauth_protected_resource"):
        opr_ok = wk["oauth_pr"]["valid_json"] or p.get("www_authenticate", False)
        checks.append(_c_check(
            "oauth_protected_resource", "API, Auth, MCP & Skill Discovery", "OAuth Protected Resource",
            "pass" if opr_ok else "fail", True,
            f"/.well-known/oauth-protected-resource -> HTTP {wk['oauth_pr']['status']}, www-authenticate={p.get('www_authenticate', False)}",
        ))
    if want("auth_md"):
        checks.append(_c_check(
            "auth_md", "API, Auth, MCP & Skill Discovery", "Auth.md agent registration",
            "pass" if wk["auth_md_ok"] else "fail", True,
            f"/auth.md -> HTTP {wk['auth_md_status']}",
        ))
    if want("mcp_server_card"):
        mcp_ok = any(c["valid_json"] for c in wk["mcp_cards"])
        checks.append(_c_check(
            "mcp_server_card", "API, Auth, MCP & Skill Discovery", "MCP Server Card",
            "pass" if mcp_ok else "fail", False,
            "Valid MCP Server Card JSON found." if mcp_ok else "No valid /.well-known/mcp/server-card.json or /.well-known/mcp.json found.",
            None if mcp_ok else "Publish /.well-known/mcp/server-card.json describing your MCP endpoint and capabilities.",
            None if mcp_ok else f"Publish {sig['root']}/.well-known/mcp/server-card.json for your Model Context Protocol server.",
        ))
    if want("a2a_agent_card"):
        a2a_ok = any(c["valid_json"] for c in wk["a2a_cards"])
        checks.append(_c_check(
            "a2a_agent_card", "API, Auth, MCP & Skill Discovery", "A2A Agent Card",
            "pass" if a2a_ok else "fail", True,
            "Valid A2A agent card found." if a2a_ok else "No /.well-known/agent-card.json or /.well-known/agent.json found.",
        ))
    if want("agent_skills"):
        sk = wk["agent_skills"]
        sk_ok = sk["valid_json"] and isinstance(sk["data"], dict) and isinstance(sk["data"].get("skills"), list)
        checks.append(_c_check(
            "agent_skills", "API, Auth, MCP & Skill Discovery", "Agent Skills index",
            "pass" if sk_ok else "fail", False,
            f"/.well-known/agent-skills/index.json valid ({len(sk['data'].get('skills', []))} skills)" if sk_ok else f"/.well-known/agent-skills/index.json missing or invalid (HTTP {sk['status']}).",
            None if sk_ok else "Publish /.well-known/agent-skills/index.json listing machine-readable agent skills.",
            None if sk_ok else f"Publish {sig['root']}/.well-known/agent-skills/index.json with a valid skills array.",
        ))
    if want("webmcp"):
        checks.append(_c_check(
            "webmcp", "API, Auth, MCP & Skill Discovery", "WebMCP",
            "pass" if wm["exposed"] else "fail", False,
            f"Static DOM/script check: annotated_forms={wm['annotated_forms']}, registerTool={wm['registerTool_calls']}.",
            None if wm["exposed"] else "Expose WebMCP tools via document.modelContext.registerTool() or declarative form attributes.",
            None if wm["exposed"] else "Add WebMCP `toolname`/`tooldescription` on forms or register tools via `document.modelContext.registerTool()`.",
        ))
    if want("ard_manifest"):
        ard_ok = (wk["ard_val"] is not None and not wk["ard_val"]["errors"]) or dns.get("ard_dns_found")
        checks.append(_c_check(
            "ard_manifest", "API, Auth, MCP & Skill Discovery", "ARD (Agentic Resource Discovery)",
            "pass" if ard_ok else "fail", False,
            f"ARD manifest at {wk['ard_url']} valid." if ard_ok else f"No valid ai-catalog.json at {wk['ard_url']} (HTTP {wk['ard_status']}).",
            None if ard_ok else "Publish /.well-known/ai-catalog.json conforming to ARD 1.0 (specVersion + entries).",
            None if ard_ok else f"Create {sig['root']}/.well-known/ai-catalog.json with specVersion '1.0' and valid urn:air entries.",
        ))
    if want("poppy"):
        pop = wk["poppy"]
        pop_ok = pop["valid_json"] and isinstance(pop["data"], dict) and bool(pop["data"].get("protocol_version") and pop["data"].get("organization"))
        checks.append(_c_check(
            "poppy", "API, Auth, MCP & Skill Discovery", "Personal Agent Protocol (Poppy)",
            "pass" if pop_ok else "fail", True,
            f"/.well-known/poppy.json -> HTTP {pop['status']}",
        ))

    # 5. Commerce (4) -- informational / not_checked unless e-commerce detected or forced
    commerce_active = include_commerce or p["ecommerce_detected"]
    for cid, title, ok_cond, detail in (
        ("x402", "x402 Protocol", bool(com["x402_hits"]), f"HTTP 402 / payment headers on {com['x402_hits'] or 'none'}"),
        ("mpp", "MPP (Machine Payment Protocol)", com["mpp_ok"], "OpenAPI MPP payment metadata found" if com["mpp_ok"] else "No OpenAPI MPP metadata"),
        ("ucp", "Universal Commerce Protocol (UCP)", com["ucp"]["valid_json"], f"/.well-known/ucp -> HTTP {com['ucp']['status']}"),
        ("acp", "Agentic Commerce Protocol (ACP)", com["acp"]["valid_json"], f"/.well-known/acp.json -> HTTP {com['acp']['status']}"),
    ):
        if not want(cid):
            continue
        if not commerce_active:
            checks.append(_c_check(cid, "Commerce", title, "not_checked", True, "No e-commerce signals detected; skipped."))
        else:
            checks.append(_c_check(cid, "Commerce", title, "pass" if ok_cond else "fail", True, detail))

    # Category scores (non-optional scored checks only, matching live IsItAgentReady math)
    cats_order = ["Discoverability", "Content", "Bot Access Control", "API, Auth, MCP & Skill Discovery", "Commerce"]
    categories = {}
    total_passed = 0
    total_scored = 0
    for cat in cats_order:
        items = [c for c in checks if c["category"] == cat]
        if not items:
            continue
        scored = [c for c in items if not c["optional"] and c["status"] in ("pass", "fail")]
        passed = sum(1 for c in scored if c["status"] == "pass")
        total = len(scored)
        total_passed += passed
        total_scored += total
        pct = round((passed / total) * 100) if total else None
        categories[cat] = {"score": pct, "passed": passed, "total": total}

    overall_pct = round((total_passed / total_scored) * 100) if total_scored else 0
    has_advanced = any(
        c["id"] in ("mcp_server_card", "agent_skills", "ard_manifest", "api_catalog", "webmcp") and c["status"] == "pass"
        for c in checks
    )
    if overall_pct >= 80 and has_advanced:
        level, level_name = 5, "Agent-Native"
    elif overall_pct >= 65:
        level, level_name = 4, "Agent-Interactive"
    elif overall_pct >= 45:
        level, level_name = 3, "Agent-Readable"
    elif overall_pct >= 25:
        level, level_name = 2, "Crawl-Ready"
    else:
        level, level_name = 1, "Not Agent-Ready"

    return {
        "methodology": "Cloudflare IsItAgentReady (local implementation, 23 checks / 5 categories)",
        "preset": preset,
        "score": overall_pct,
        "passed": total_passed,
        "total_scored": total_scored,
        "level": f"Level {level}",
        "level_name": level_name,
        "commerce_evaluated": commerce_active,
        "categories": categories,
        "checks": checks,
    }


# --------------------------------------------------------------------------- rendering & persistence


def render_markdown(report: dict, *, include_prompts: bool = False) -> str:
    lines = [
        f"# AI Visibility & Agent Readiness Audit -- `{report['host']}`",
        "",
        f"- **Target URL:** {report['url']}",
        f"- **Checked at:** {report['checked_at']}",
        f"- **Mode:** `{report['mode']}` | **IsItAgentReady preset:** `{report['preset']}`",
        "",
        "> **Honest-Reporting Context:** Google Search states that generative AI optimization is still SEO and ignores `llms.txt` and `Content-Signal`. Treat `llms.txt`, `Content-Signal`, WebMCP, ARD, and MCP cards as emerging agent-ergonomics and non-Google discovery layers, and always report AI search crawlers (`OAI-SearchBot`, `Claude-SearchBot`, `PerplexityBot`) separately from model-training bots (`GPTBot`, `ClaudeBot`, `Google-Extended`).",
        "",
    ]

    if report.get("hostinger"):
        h = report["hostinger"]
        lines += [
            f"## 1. Hostinger AI Visibility Score: **{h['score']}/100** ({h['grade']} -- {h['label']})",
            "",
            "| Theme | Score | Max |",
            "|---|---:|---:|",
        ]
        for t, s in h["themes"].items():
            lines.append(f"| {t} | {s['score']} | {s['max']} |")
        lines += ["", "| Theme | Check | Status | Points | What We Found |", "|---|---|---|---:|---|"]
        for c in h["checks"]:
            lines.append(f"| {c['theme']} | {c['title']} | `{c['status']}` | {c['points']}/{c['max_points']} | {c['what_we_found']} |")
        lines.append("")

    if report.get("isitagentready"):
        ir = report["isitagentready"]
        lines += [
            f"## 2. IsItAgentReady Score: **{ir['score']}%** ({ir['passed']}/{ir['total_scored']}) -- **{ir['level']} ({ir['level_name']})**",
            "",
            "| Category | Score | Passed |",
            "|---|---:|---:|",
        ]
        for cat, s in ir["categories"].items():
            sc = f"{s['score']}%" if s["score"] is not None else "Not checked"
            lines.append(f"| {cat} | {sc} | {s['passed']}/{s['total']} |")
        lines += ["", "| Category | Check | Optional | Status | Detail |", "|---|---|---|---|---|"]
        for c in ir["checks"]:
            opt = "Yes" if c["optional"] else "No"
            lines.append(f"| {c['category']} | {c['title']} | {opt} | `{c['status']}` | {c['detail']} |")
        lines.append("")

    if include_prompts:
        prompts = []
        seen_titles = set()
        for src in (report.get("hostinger"), report.get("isitagentready")):
            if not src:
                continue
            for c in src["checks"]:
                p_txt = c.get("copy_prompt")
                if p_txt and c["status"] in ("fail", "partial") and c["title"] not in seen_titles:
                    seen_titles.add(c["title"])
                    prompts.append((c["title"], c.get("how_to_fix") or c.get("how_to_implement") or "", p_txt))
        if prompts:
            lines += ["## 3. Remediation Prompts & Fixes", ""]
            for title, fix, p_txt in prompts:
                lines += [f"### {title}", f"- **Fix:** {fix}", f"- **Copy Prompt:** `{p_txt}`", ""]

    return "\n".join(lines)


def _print_console(report: dict, *, include_prompts: bool = False) -> None:
    print(f"AI Visibility & Agent Readiness Audit: {report['url']}")
    if report.get("hostinger"):
        h = report["hostinger"]
        print(f"\n[Hostinger AI Visibility] {h['score']}/100 -- {h['grade']} ({h['label']})")
        for theme, vals in h["themes"].items():
            print(f"  - {theme:<14} {vals['score']:>4}/{vals['max']}")
        for c in h["checks"]:
            if c["status"] != "pass":
                print(f"    [{c['status']:>11}] {c['title']} ({c['points']}/{c['max_points']}): {c['what_we_found']}")
    if report.get("isitagentready"):
        ir = report["isitagentready"]
        print(f"\n[IsItAgentReady ({ir['preset']})] {ir['score']}% ({ir['passed']}/{ir['total_scored']}) -- {ir['level']} ({ir['level_name']})")
        for cat, vals in ir["categories"].items():
            sc = f"{vals['score']}%" if vals["score"] is not None else "n/a"
            print(f"  - {cat:<34} {sc:>4} ({vals['passed']}/{vals['total']})")
        for c in ir["checks"]:
            if c["status"] == "fail" and not c["optional"]:
                print(f"    [       fail] {c['title']}: {c['detail']}")
    if include_prompts:
        print("\n[Copyable Fix Prompts]")
        seen = set()
        for src in (report.get("hostinger"), report.get("isitagentready")):
            if not src:
                continue
            for c in src["checks"]:
                if c.get("copy_prompt") and c["status"] in ("fail", "partial") and c["title"] not in seen:
                    seen.add(c["title"])
                    print(f"  * {c['title']}: {c['copy_prompt']}")


def run_audit(
    url: str,
    *,
    mode: str = "both",
    preset: str = "all",
    include_a2a: bool = False,
    include_commerce: bool = False,
    run_ua_probe: bool = True,
    run_dns: bool = True,
    timeout: int = 12,
) -> dict:
    fetcher = Fetcher(timeout=timeout)
    sig = _collect_shared_signals(fetcher, url, run_ua_probe=run_ua_probe, run_dns=run_dns)
    if not sig["reachable"]:
        return {
            "error": sig["page_rec"]["error"] or f"HTTP {sig['page_rec']['status']}",
            "url": sig["url"],
            "host": sig["host"],
        }

    report: dict[str, Any] = {
        "url": sig["url"],
        "final_url": sig["final_url"],
        "host": sig["host"],
        "checked_at": _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds"),
        "facts_checked_on": CHECKED_ON,
        "mode": mode,
        "preset": preset,
    }
    if mode in ("both", "hostinger"):
        report["hostinger"] = evaluate_hostinger(sig)
    if mode in ("both", "isitagentready"):
        report["isitagentready"] = evaluate_isitagentready(
            sig,
            preset=preset,
            include_a2a=include_a2a,
            include_commerce=include_commerce,
        )
    report["signals"] = {
        "robots_bot_matrix": sig["robots"]["bot_matrix"],
        "ua_probe": sig["ua_probe"],
        "dns_aid": sig["dns_aid"],
        "markdown": sig["markdown"],
        "llms_status": sig["llms"]["status"],
        "jsonld_types": sig["jsonld"]["types"],
    }
    return report


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    parser = argparse.ArgumentParser(description="Local Hostinger AI Visibility + IsItAgentReady Auditor")
    parser.add_argument("url", help="Target website URL or domain")
    parser.add_argument("--mode", choices=("both", "hostinger", "isitagentready"), default="both")
    parser.add_argument("--preset", choices=("all", "content", "api"), default="all",
                        help="IsItAgentReady scan preset (default: all)")
    parser.add_argument("--include-a2a", action="store_true", help="Include A2A Agent Card check")
    parser.add_argument("--include-commerce", action="store_true", help="Force Commerce checks (x402, MPP, UCP, ACP)")
    parser.add_argument("--no-ua-probe", action="store_true", help="Skip AI bot user-agent HTTP probes")
    parser.add_argument("--no-dns", action="store_true", help="Skip DNS-AID DoH lookups")
    parser.add_argument("--prompts", action="store_true", help="Include copyable remediation prompts")
    parser.add_argument("--timeout", type=int, default=12, help="Per-request HTTP timeout in seconds")
    parser.add_argument("--out-dir", help="Write AI-AGENT-READINESS.md and ai-agent-readiness.json into directory")
    parser.add_argument("--markdown", action="store_true", help="Print Markdown report to stdout")
    parser.add_argument("--json", action="store_true", help="Print JSON report to stdout")
    args = parser.parse_args()

    report = run_audit(
        args.url,
        mode=args.mode,
        preset=args.preset,
        include_a2a=args.include_a2a,
        include_commerce=args.include_commerce,
        run_ua_probe=not args.no_ua_probe,
        run_dns=not args.no_dns,
        timeout=args.timeout,
    )
    if "error" in report:
        print(json.dumps(report, indent=2) if args.json else f"Error auditing {report['url']}: {report['error']}", file=sys.stderr)
        return 1

    if args.out_dir:
        out = Path(args.out_dir)
        out.mkdir(parents=True, exist_ok=True)
        (out / "ai-agent-readiness.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
        (out / "AI-AGENT-READINESS.md").write_text(render_markdown(report, include_prompts=True), encoding="utf-8")

    if args.json:
        print(json.dumps(report, indent=2))
    elif args.markdown:
        print(render_markdown(report, include_prompts=args.prompts))
    else:
        _print_console(report, include_prompts=args.prompts)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
