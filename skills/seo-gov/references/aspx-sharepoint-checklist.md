# ASPX, SharePoint & Government Portal SEO Checklist

Use this checklist for every `.aspx`, ASP.NET WebForms, SharePoint, or Umbraco `.gov` audit.

## 1. URLs, Case Sensitivity & Redirects
- [ ] **Port 80 (HTTP) → HTTPS:** `http://<domain>/` returns `301 Permanent Redirect` (not timeout, not `302`).
- [ ] **301 vs 302:** ASP.NET `Response.Redirect()` defaults to `302`; verify `301` on `/`, `/ar`, `/en`, `default.aspx`, and domain canonicalization.
- [ ] **IIS Case Sensitivity:** IIS serves `/AboutUs/` and `/aboutUs/` as `200 OK`; enforce lowercase IIS URL Rewrite rule + canonical.
- [ ] **`default.aspx` Duplication:** Consolidate `/`, `/ar`, `/ar/Pages/default.aspx`, and `?lcid=1025`.
- [ ] **GUID / Query-String URLs:** Flag `?ProgramId=<uuid>`, `?RecordID=`, `?ID=` and recommend clean slugs + dynamic `<title>`.

## 2. Master Page, Reverse Proxy & `<head>`
- [ ] **Proxy Port / Protocol Leaks:** Behind F5 BIG-IP / WAF, check for `:443` in `rel="canonical"` and `http://` in `hreflang` (`Request.Url` misreading terminated TLS).
- [ ] **Duplicate Canonicals:** Master Page + Page Layout often emit two `<link rel="canonical">` tags.
- [ ] **Boilerplate Meta Tags:** Check if Master Page hardcodes identical `<meta name="description">` and `<meta name="keywords">` across all pages.
- [ ] **Soft-404 `PageNotFoundError.aspx`:** Check raw `curl -I` status codes for JS redirects (`window.location.replace(...)`) masquerading as `200`/`302`.

## 3. `__VIEWSTATE` & `__doPostBack`
- [ ] **`__VIEWSTATE` Bloat:** Measure `<input type="hidden" name="__VIEWSTATE">` size; recommend `EnableViewState="false"` on public read-only pages/controls.
- [ ] **`__doPostBack` Links:** Flag `<asp:LinkButton>` or GridView pagination using `javascript:__doPostBack(...)` instead of `<a href="...">`.
- [ ] **PostBack Action Leak:** When URL rewriting is active, verify `<form runat="server">` sets `form1.Action = Request.RawUrl;`.

## 4. Hybrid `.aspx` + Vue/Angular/React (`.ashx` Handlers)
- [ ] **Raw vs Rendered Diff:** Compare `curl` HTML against live Chrome DOM.
- [ ] **Unrendered Templates:** Flag `{{...}}` in `<h1>`, `<title>`, or body text.
- [ ] **Thin Raw HTML:** Flag pages with `<250` words in raw HTML or navigation hidden behind `DataHandler.ashx`.

## 5. Discovery, Caching & Schema
- [ ] **Root Files:** `/robots.txt`, `/sitemap.xml`, `/llms.txt`, `/.well-known/security.txt`.
- [ ] **Caching:** Flag `Cache-Control: private, max-age=0` and `<meta http-equiv="Cache-control" content="no-cache">`.
- [ ] **Full TLS Certificate Chain (IPv4 & IPv6):** Verify server sends leaf + Intermediate CA (`len(chain) >= 2`); missing intermediates pass cached Chrome AIA but fail Edge/mobile/HSTS with `ERR_CERT_AUTHORITY_INVALID`.
- [ ] **JSON-LD Schema:** Check for `GovernmentOrganization`, `WebSite`, `BreadcrumbList`, `GovernmentService`, `NewsArticle`, and absolute `https://` `og:image`.
