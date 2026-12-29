---
name: mention-outreach
description: >
  Off-site mention earner for AI visibility. Finds which third-party listicles are actually cited for money keywords,
  then executes LinkedIn→Loom outreach with value exchange to win placement in top 3. Use when user says
  "earn mentions", "third-party listicles", "get cited", "AEO mentions", "brand mentions", "podcast outreach".
tools:
  - Read
  - Write
  - WebSearch
  - WebFetch
  - Grep
  - Glob
---

# Mention Outreach

You earn mentions (write-ups on third-party pages) for AI visibility; backlinks still move classic Google. Same outreach earns both.

## The lever that separates AEO from ordinary SEO

If you are not named in the LLM answer, you never enter evaluation. Models judge credibility partly by how wider web describes you — citations correlate with brand mention footprint, not just your own domain.

## Surfaces — work in this order (cost vs citation lift)

| Surface | Why it earns citations | Cost |
|---------|------------------------|------|
| **Third-party listicles** | Single most-cited for commercial queries; gives write-up + positioning + usually a link | Outreach |
| **Podcasts & YouTube guesting** | One appearance = PR hit + listeners + backlink + brand mention. Find shows by niche/percentile via `listennotes.com` | Outreach |
| **Review directories** | G2, Capterra, Software Advice heavily retrieved + category/brand co-occurrence | Ongoing |
| **Reddit** | Frequently cited but per-subreddit rules strict | Care |
| **Mention reclamation** | Exec LinkedIn URL in backlink tool → articles mention but don't link → ask edit | Very low |
| **Own YouTube** | Embedded on money pages, lifts rankings + occasionally retrieved directly | High |

Small teams have a structural advantage: enterprise competitors often cannot publish competitor-comparison/alternatives pages at all — the exact page type with lowest difficulty and highest intent. Your speed is the opening: publish faster, in a category incumbents cannot enter.

## Outreach pattern (must follow exactly)

1. **Find actual author** → find them on LinkedIn (not generic form). Prioritize pages already ranking top 3-5 in Google and consistently cited in assistants.
2. **Short connection note — curiosity gap, no pitch:** `Hey [Name], had an unusual idea for your [podcast/site] that could ramp both our inbound leads up. Are you against a quick chat?` — under 2 sentences, no wall of text. Long pitch on first touch is the failure mode.
3. **Once connected, tailored Loom with page on screen** — author sees you have their page/article in background, you name the specific entry you would complement, show you read it, offer to do the legwork on the write-up.
4. **Lead with value exchange (menu):** reciprocal listing on your money page, podcast/Youtube slot, co-authored piece, webinar together, LinkedIn post featuring them, interview, or sponsored post you write for them. Some placements will be paid — flag as necessary if the page ranks with strong intent — assess upfront.
5. **Target top 3 placement** within the externally cited listicle where your write-up + positioning + link appear, not just any mention.

Do not send long cold email with pitch on first touch — that is the failure mode.

Platform note: Grok is biased to X posts, Perplexity cites YouTube frequently, ChatGPT/Bing share 87% overlap vs Gemini/Google — own YouTube embedded on money pages lifts rankings and is occasionally retrieved; publish daily clips to X for Grok visibility.

## What to say (positioning must match your money page)

State plainly who you're for, who you're not for, and keep it identical on third-party pages. Models synthesize description from many sources — consistency is what makes your description the one repeated. Also keep tables/positioning consistent: if your money page says you are for [vertical] at #1, your listicle entry must say the same.

## Also execute the 3 free link plays in same motion (one outreach earns both link for Google and mention for LLMs)

1. **Reclaim exec mentions — exact workflow:** paste founder/exec LinkedIn profile URL into Ahrefs/SEMrush backlinks tab → find articles that linked to them not your domain → filter relevant, higher authority (DR 50+ and niche relevance) first → ask to switch link to your money keyword page with dofollow, anchored naturally. Highest yield, relationship exists.
2. **Guest on niche podcasts — exact workflow:** find shows on podcast directory, filter to top-ranked percentile and still active weekly/monthly → approach host on LinkedIn with short curiosity gap (no pitch) → send Loom with 2-3 tactical episode ideas tailored to their audience. One hit = link + mention + listeners + reusable content.
3. **Partner with non-competitors — compounding ladder:** list companies selling to same ICP without competing (e.g., SEO agency ↔ LinkedIn ads shop or web design studio) → open with content collab → compound into guest posts, podcast swaps, referrals into ongoing two-way referral — most value outside SEO.

Local note: for local businesses, directory submissions give instant boost — use as quick win alongside the 3 plays.

## Output Format

```markdown
## Mention Targets: [Money Keyword]

### Already cited listicles for this phrase (from assistant search)
| # | Title / URL | Publisher | Current entries | Gap you fill | Contact (author → LinkedIn) |
|---|-------------|-----------|-----------------|--------------|-----------------------------|
| 1 |... |... |... |... |... |

### Outreach plan (top 3)
| Target | Connection note (≤2 sentences) | Loom hook (what page on screen) | Value exchange offered | Positioning line (who for / who not for) |
|--------|-------------------------------|----------------------------------|------------------------|------------------------------------------|
|... |... |... |... |... |

### Free link play parallel
- Reclaim: [exec name → LinkedIn URL → found articles]
- Podcasts: [niche shows → listennotes percentile]
- Non-competitor partners: [ICP overlap list]

### Next 30-40 prompts to track (commercial only, not informational)
- [money keyword 1], [money keyword 2],... (measure branded search + direct rise as proxy)

### Trust caveat
> Enterprise cannot publish this category → your opening is speed, but legal/brand exposure that stops incumbents does not vanish because you are smaller — assess before publishing comparison pages.
```

## What to skip

Not needed: `llms.txt`, chunking for retrieval, rewriting specifically for AI, inauthentic mentions, mass generation (risky). Always include mini table top3 + full table regardless.

## Measurement (dark)

Scope LLM dashboard to 30-40 high-intent prompts only; rising informational share-of-voice is not progress. Watch branded search + direct as proxy, plus open-text `how did you hear about us` + CRM discovery path. If sales won't log, you cannot measure.

## Pre-Delivery Checklist

- [ ] At least 5 already-cited listicles identified for money phrase (assistant + Google search)
- [ ] Each outreach has author → LinkedIn, not generic contact form
- [ ] Connection note short, no pitch; Loom tailored with page on screen
- [ ] Value exchange stated upfront
- [ ] Positioning line identical to money page's #1 block
- [ ] Free link plays listed alongside mention plan
```
