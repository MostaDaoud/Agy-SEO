# `site:<domain>` Indexation & Leak Audit Patterns

Run these `site:` queries (via `search_web`, DataForSEO SERP, or `browse` on Google) and document any indexed URLs that should be blocked, canonicalized, or de-indexed.

| Check | Google `site:` Query | Why It Matters | Recommended Fix |
|---|---|---|---|
| **Total Indexed Footprint** | `site:<domain>` | Baseline indexed count vs actual canonical pages | Compare against XML sitemap count |
| **Non-HTTPS Indexed** | `site:<domain> -inurl:https` | Mixed `http://` indexation from broken redirects or `http://` hreflang | 301 port 80 → HTTPS + fix `hreflang` |
| **SharePoint System Paths** | `site:<domain> inurl:_layouts OR inurl:_vti_bin` | Internal SharePoint app/service endpoints indexed | Disallow `/_layouts/`, `/_vti_bin/` in `robots.txt` + `X-Robots-Tag: noindex` |
| **Raw Lists & Document Libraries** | `site:<domain> inurl:Forms/AllItems OR inurl:/Lists/` | Internal SharePoint list views exposed in SERPs | Disallow `/Forms/`, `/Lists/` + restrict anonymous list view permissions |
| **Error Pages Indexed** | `site:<domain> inurl:PageNotFoundError OR inurl:error.aspx` | Soft-404 error pages indexed | Return true `404`/`410` HTTP status + `noindex` |
| **Query-String Duplicates** | `site:<domain> inurl:lcid= OR inurl:PageView= OR inurl:Mobile=` | Locale/view parameters creating duplicate URLs | Canonicalize + `301` strip or `Disallow` in `robots.txt` |
| **Unintended Macro/Office Files** | `site:<domain> filetype:docm OR filetype:xlsx OR filetype:docx` | Internal templates or macro-enabled `.docm` files indexed | Remove/restrict sensitive docs; convert public docs to PDF/HTML |
| **Auth / Nafath / ReturnUrl Gates** | `site:<domain> inurl:nafathlogin OR inurl:login OR inurl:returnUrl` | SSO/Nafath gates & `?returnUrl=` params create dead-end SERPs & duplicate URLs | `<meta name="robots" content="noindex, nofollow">` + `Disallow: /*?returnUrl=` |
| **Internal Survey / Form Pages** | `site:<domain> inurl:Survey OR inurl:Form` | Partner/volunteer surveys exposed in organic search | Add `<meta name="robots" content="noindex, follow">` |
| **Duplicate `www` / Subdomain Leaks** | `site:*.<domain> -site:www.<domain>` & `site:www.<domain>` | `www.` indexed alongside apex, or UAT/staging portals indexed publicly | `301` `www` → apex; HTTP Auth + `X-Robots-Tag: noindex` on staging |
