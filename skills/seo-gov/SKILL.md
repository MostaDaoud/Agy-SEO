---
name: seo-gov
description: "Government & Enterprise ASPX/SharePoint/Umbraco SEO, UI/UX Click-Through, and site: Indexation Audit skill (fork of /seo). Audits .gov/.gov.sa portals for ASPX/SharePoint traps (port 80 timeouts, :443/http:// canonicals & hreflang, ViewState/PostBack, CSR {{...}} templates, Cache-Control: private, missing robots.txt/sitemap.xml/llms.txt), drives live Chrome via browse + computer-use to click through every header-to-footer link for UI/UX/content/broken-media QA, runs a full site:<domain> indexation leak audit, and exports the 4-tab NHIS/FFM Google Sheet."
user-invocable: true
argument-hint: "[url]"
license: MIT
metadata:
  author: Mostafa Dawood (forked from AgriciDaniel seo v2.6.4)
  version: "2.7.1"
  category: seo
---

# SEO-Gov: Government & ASPX Portal Audit Engine

**Invocation:** `/seo-gov <url>` (or `/seo-gov indexation <url>`, `/seo-gov click-audit <url>`).

`seo-gov` is an agenticized fork of `/seo` engineered specifically for **government portals (`.gov`, `.gov.sa`) and enterprise ASP.NET WebForms / SharePoint / Umbraco (`.aspx`) websites**. It combines technical crawl diagnostics, live **header-to-footer browser click-through QA** (`browse` + `computer-use`), a **`site:<domain>` indexation leak audit**, and **NHIS/FFM-format Google Sheets reporting**.

---

## Core 4-Phase Workflow

### Phase 1: Infrastructure, ASPX & SharePoint Technical Crawl
Run `${CLAUDE_SKILL_DIR}/scripts/gov_crawl.py <url>` (or inspect manually via `curl.exe` + Python) and check every item in `references/aspx-sharepoint-checklist.md`:
1. **Protocol, Port 80 & TLS Chain:**
   - Verify `http://<domain>/` returns `301` to `https://` (never timeout or `302`).
   - Check server-sent TLS chain (`get_unverified_chain()`) on both **IPv4 and IPv6** (`len >= 2`): servers sending only `1` leaf cert (omitting Intermediate CA) pass cached Chrome AIA but fail Edge/mobile/HSTS with *"Your connection isn't private"* (`ERR_CERT_AUTHORITY_INVALID`).
2. **Discovery Files & AI/Agent Readiness (`/seo ai-ready`):** Check `/robots.txt`, `/sitemap.xml`, `/sitemap_index.xml`, `/ar/sitemap.xml`, `/en/sitemap.xml`, `/llms.txt`, `/llms-full.txt`, `/.well-known/security.txt`, `/.well-known/ai-catalog.json` for real `200` responses (flag SharePoint `PageNotFoundError.aspx` soft-404s or `500`s). `${CLAUDE_SKILL_DIR}/scripts/gov_crawl.py` automatically runs `ai_agent_audit.py` (unless `--skip-ai-ready` is passed) to score **Hostinger AI Visibility (26 checks, 100 pts, Grade A-F)** and **Cloudflare IsItAgentReady (23 checks, Level 1-5)**; run standalone via `"${CLAUDE_PLUGIN_ROOT}/scripts/claude-seo" run ai_agent_audit.py <url> --out-dir {domain}-audit --prompts` when needed.
3. **ASPX / SharePoint / Reverse-Proxy Traps:**
   - **F5 BIG-IP / WAF proxy leaks:** `:443` or `http://` inside `<link rel="canonical">` and `hreflang`.
   - **Duplicate canonicals & `default.aspx`:** `/`, `/ar`, `/ar/Pages/default.aspx`, `?lcid=1025`, and IIS case variations (`/AboutUs` vs `/aboutUs`).
   - **302 instead of 301:** ASP.NET `Response.Redirect()` defaults to `302`.
   - **`__VIEWSTATE` & `__doPostBack`:** Flag heavy `__VIEWSTATE` payloads and `javascript:__doPostBack(...)` links in nav/pagination.
   - **Hybrid `.ashx` + Vue/Angular/React CSR:** Compare raw HTML (`curl`) vs rendered DOM (`browse`) for unrendered `{{...}}` strings in `<h1>`/`<title>`, missing `<a href>` nav links, and thin raw HTML (`<250` words).
   - **Caching:** Flag `Cache-Control: private, max-age=0` and `<meta http-equiv="Cache-control" content="no-cache">`.

### Phase 2: Header-to-Footer Browser & Computer-Use Click-Through QA
Use **`browse`** (user's real Chrome session) -- and **`computer-use`** when native OS dialogs, PDFs/downloads, or non-DOM UI interactions occur -- to test the live site from **header to footer**:
1. **Header & Navigation:** Click/expand every top-level menu, dropdown, language switcher (`AR` / `EN`), search bar, and accessibility widget.
2. **Body & Service Cards:** Click through hero CTAs, e-services, program cards, news items, and pagination.
3. **Footer:** Click every footer link, social link, privacy/SLA/terms link, and external license badge (e.g., DGA Raqmi).
4. **Per-Page UI/UX & Content Audit (Document Every Defect):**
   - HTTP status (`404`, `500`, SharePoint `PageNotFoundError.aspx` soft-404).
   - **Real Core Web Vitals (`LCP`, `CLS`, `TTFB`, `FCP`)** via `PerformanceObserver` in `scripts/browser_click_audit.js`.
   - Broken images (`naturalWidth === 0`) and missing `alt` text.
   - Empty, placeholder (`"No data available"`), or ultra-thin content: **measure true `<main>` body words** (strip `header, footer, nav, script, style, noscript` so shared chrome/inline CSS never inflate counts) and flag **`0–50` true words** (e.g., `SingleEvent`, `SinglePost`, `Error404`, `uc.htm`, `0`-word SPAs) + unrendered `{{...}}`. Do not flag `> 50` word pages as thin content unless requested.
   - **AR ↔ EN content parity:** Flag locale mismatches (e.g., `404` or empty EN page vs. populated AR page).
   - Heading hierarchy (`H6` before `H1`, multiple/missing `H1`, empty `H2`/`H3`) -- **always list the exact URLs and `<h1>` texts** when multiple `<h1>`s exist.
   - **Mobile (`390x844`) & Widget Collisions:** Horizontal overflow (`scrollWidth > innerWidth`) and floating widget bounding-box collisions (e.g., accessibility widget covering cookie/CTA buttons).
   - Desktop (`1440x900`) & Mobile (`390x844`) screenshots saved to `{domain}-audit/screenshots/`.

### Phase 3: `site:<domain>` Full Indexation & Leak Audit (Via User's Browser)
**Always run this phase using the user's real Chrome browser (`browse`) directly on `https://www.google.com/search?q=site:<domain>`** (do NOT rely on `search_web` AI summaries or third-party SERP APIs for `site:` operator counts). Paginate through the live Google SERP (`&start=0`, `10`, `20`, ... until results end, calling `handoff()` immediately if Google prompts verification) to capture the exact indexed count and full list of indexed URLs, then cross-check against `references/indexation-leak-patterns.md`:
1. **Total indexed footprint & full URL harvest:** `site:<domain>` (paginated) + `site:*.<domain> -site:www.<domain>`.
2. **Leak & Bloat Checks (Pages Indexed That Should NOT Be):**
   - `site:<domain> inurl:_layouts` OR `inurl:_vti_bin` (SharePoint system folders)
   - `site:<domain> inurl:Forms/AllItems` OR `inurl:/Lists/` (SharePoint raw lists/libraries)
   - `site:<domain> inurl:PageNotFoundError` OR `inurl:error.aspx` (Error pages)
   - `site:<domain> inurl:lcid=` OR `inurl:PageView=` OR `inurl:RecordID=` (Query-string duplicates)
   - `site:<domain> filetype:docm OR filetype:xlsx OR filetype:pdf` (Unintended internal/macro docs)
   - Survey/form pages, `www` vs apex duplicates, `http://` non-HTTPS URLs, and `302` redirect URLs.
3. **Live Browser Reachability of All Indexed URLs:** Test all harvested `site:<domain>` URLs in the user's Chrome browser (from their local network): chunk same-origin `fetch()` in batches of `<= 40` (to avoid 30s eval timeouts), use `waitUntil: "commit"` on subdomains, and verify any `status=0` URL with `curl -I -L` so cross-origin `302` redirects are never mislabeled as timeouts.
4. **Output:** `{domain}-audit/INDEXATION-REPORT.md` listing indexed count estimates, leaked URLs by risk level, and exact `robots.txt` / `X-Robots-Tag` / `301` remediation rules.

### Phase 4: Synthesis, Dev-Ready `fixes/` Pack & Google Sheet
1. Score using `/seo` weights: Technical SEO (22%), Content Quality (23%), On-Page SEO (20%), Schema (10%), Performance/CWV (10%), AI Search Readiness (10% -- informed by `ai-agent-readiness.json` + GEO checks), Images (5%).
2. Persist Markdown + JSON + **dev-ready `fixes/` pack** (`robots.txt`, `web.config`, `schema-graph.json`, `llms.txt`) under `{domain}-audit/`:
   - `FULL-AUDIT-REPORT.md`, `ACTION-PLAN.md`, `INDEXATION-REPORT.md`, `UI-UX-CLICK-AUDIT.md`, `AI-AGENT-READINESS.md`, `ai-agent-readiness.json`, `audit-data.json`, `crawl-results.json`.
3. Export CSVs & populate Google Sheet `{domain-slug}-all-urls-issues` via `gsheets` CLI with **6 tabs**:
   - `All URLs & Issues` (22 columns)
   - `Broken & Non-200 URLs` (5 columns)
   - `Duplicate Titles` (4 columns)
   - `Sitewide Issues` (5 columns)
   - `Indexation Audit (site:)` (6 columns: `Indexed URL`, `Google SERP Title`, `Category`, `Should Be Indexed?`, `Risk / Impact`, `Recommended Fix`)
   - `UI-UX Click Audit` (12 columns: `Zone`, `Link Text`, `URL`, `HTTP Status`, `Page Title`, `Rendered Words`, `Images Total`, `Broken Images`, `Missing Alt`, `Horizontal Overflow`, `UI/UX & Content Issues`, `Broken Image Sample`)
4. **Google Docs Reporting Option (when Docs is requested instead of Sheets):**
   - Use `gdocs mutate create` + `gdocs mutate batch` with native `HEADING_1`/`HEADING_2`, `bullet-list`, styled tables (`#D8F3DC` header shading), and `END` alignment for Arabic (avoid raw `` ` `` / `*` markdown characters; omit numerical scores when requested).
   - Place the full `site:<domain>` URL inventory (URL, browser access status, SERP title, category, action) in a dedicated **second tab**.

---

## Subagent Delegation
When running a full `/seo-gov` audit, delegate in parallel where supported:
- `seo-gov` (lead / ASPX & SharePoint crawler + indexation)
- `browse` / `seo-visual` (header-to-footer click-through QA + desktop/mobile screenshots)
- `seo-technical`, `seo-content`, `seo-schema`, `seo-geo`, `seo-agentic`, `seo-ai-ready`, `seo-sxo`
