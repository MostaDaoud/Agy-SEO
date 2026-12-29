---
name: seo-bridge
description: >
  Optional, non-destructive bridge between claude-blog (content) and claude-seo (audit).
  Adds pre-brief and post-publish SEO checks without modifying any original brand files.
  Use when user says "seo audit before write", "check page after publish", "seo bridge", "audit then write".
user-invokable: true
argument-hint: "[audit|page|geo|schema|cluster] <url-or-topic> --brand <brand>"
license: MIT
metadata:
  version: "2.7.1"
---

# SEO Bridge — claude-blog × claude-seo (Additive Only)

This skill is **purely additive**. It never overwrites `D:\SEO\MTS-Blogs/*`, `D:\SEO\e-CENS/*`, or `D:\SEO\claude-blog/*`. It orchestrates the two vendor suites:

- **Content**: `D:\SEO\claude-blog` (v2.2.0) — `blog-nw-orchestrator`, `blog-write`, 5-gate contract
- **Audit**: `D:\SEO\Agy-SEO` (v2.4.1; junction `D:\SEO\claude-seo`) — 26 `/seo` sub-skills, 19 agents, parallel audits

## When to Use (Optional Hooks)

| Hook | Command | When |
|---|---|---|
| **Phase 0: Gap Audit** | `/seo audit <site>` or `/seo page <url>` | Before Phase 1 research — finds content gaps, cannibalization, technical debt to feed the brief |
| **Phase 1b: Cluster** | `/seo cluster <seed>` | Alternative to `/blog cluster` — SERP-based semantic clustering with live DataForSEO if configured |
| **Phase 3b: GEO/Schema Check** | `/seo geo <draft.html>` + `/seo schema <draft.html>` | After `blog-reviewer` ≥90, before publish — validates AI citability (134-167w blocks) + schema |
| **Phase 5: Drift** | `/seo drift baseline` → `compare` | After publish — tracks regressions, feeds `content_decay.py` |

All hooks are **opt-in**. If not invoked, the base `blog-nw-orchestrator` 4-phase flow runs unchanged.

## Workflow Examples

### MTS-Blogs — New Neighborhood Post with Pre-Audit
```
# Optional: audit site to find missing locality
/seo audit https://movingtostafford.com --brand MTS-Blogs
# → feeds keywords to blog-nw-research
blog-nw-orchestrator "best schools in Stafford VA --brand mts"
```

### e-CENS — Enterprise Pillar + Cluster
```
# Cluster first (seo side), then write
/seo cluster "server-side tagging enterprise"
/seo content-brief "server-side tagging GA4 enterprise"
blog-nw-orchestrator "server-side tagging GA4 enterprise --brand e-cens"
# Post-publish GEO + schema validation
/seo geo https://e-cens.com/blog/server-side-tagging
/seo schema https://e-cens.com/blog/server-side-tagging
/seo drift baseline https://e-cens.com/blog/server-side-tagging
```

## Brand Resolution

Same as `blog-nw-orchestrator`: `--brand mts|e-cens|path`. Reads `brand.config.json:seo_enabled` if present (defaults to true). No credentials needed for core audit (Tier 0 = no keys). Enriched audits (GSC/CrUX/GA4) require `~/.config/claude-seo/` setup via `/seo google setup` — never in repo.

## Constraints

- Do NOT modify original brand files. Create new reports under `<brand>/reports/` if needed.
- Do NOT duplicate `claude-blog` or `claude-seo` vendor files. Reference them.
- Keep `MTS svg_enabled:false` respected — do not force charts via `/seo image-gen` for MTS.
- For `e-CENS` (formal, svg_enabled:true), `/seo image-gen` hero is allowed as alternative to Banana.
