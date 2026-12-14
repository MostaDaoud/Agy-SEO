// Reusable SEO-Gov Header-to-Footer Browser QA Script (for `browse execute`)
// Captures CWV (LCP, CLS, TTFB, FCP), interactive links, broken images, heading hierarchy,
// unrendered {{...}} templates, empty/placeholder content, and mobile widget overlap.
const TARGET_URL = "https://ffm.gov.sa/ar/Pages/default.aspx";

await page.goto(TARGET_URL, { waitUntil: "networkidle", timeout: 30000 });
await page.setViewportSize({ width: 1440, height: 900 });

// Inject PerformanceObserver for LCP & CLS before interaction
await page.evaluate(() => {
  window.__govCwv = { lcp: null, cls: 0 };
  try {
    new PerformanceObserver((list) => {
      const entries = list.getEntries();
      if (entries.length) window.__govCwv.lcp = Math.round(entries[entries.length - 1].startTime);
    }).observe({ type: "largest-contentful-paint", buffered: true });
    new PerformanceObserver((list) => {
      for (const e of list.getEntries()) {
        if (!e.hadRecentInput) window.__govCwv.cls += e.value;
      }
    }).observe({ type: "layout-shift", buffered: true });
  } catch (_) {}
});
await page.waitForTimeout(1500);

const desktopShot = files.path("gov-desktop.png");
await page.screenshot({ path: desktopShot, fullPage: false });

const audit = await page.evaluate(() => {
  const nav = performance.getEntriesByType("navigation")[0];
  const paints = performance.getEntriesByType("paint");
  const fcp = paints.find(p => p.name === "first-contentful-paint");
  const headings = Array.from(document.querySelectorAll("h1,h2,h3,h4,h5,h6")).map(h => ({
    tag: h.tagName,
    text: h.innerText.trim().slice(0, 120)
  }));
  const emptyHeadings = headings.filter(h => h.text === "").length;
  const h6BeforeH1 = (() => {
    const h1Idx = headings.findIndex(h => h.tag === "H1");
    const h6Idx = headings.findIndex(h => h.tag === "H6");
    return h6Idx !== -1 && (h1Idx === -1 || h6Idx < h1Idx);
  })();
  const imgs = Array.from(document.querySelectorAll("img")).map(i => ({
    src: i.getAttribute("src"),
    alt: i.getAttribute("alt"),
    broken: i.complete && i.naturalWidth === 0
  }));
  const bodyText = document.body.innerText.trim();
  const mainEl = (document.querySelector("main") || document.body).cloneNode(true);
  mainEl.querySelectorAll("header, footer, nav, script, style, noscript").forEach(el => el.remove());
  const mainText = (mainEl.innerText || "").trim();
  const hasPlaceholder = /no data available|لا توجد بيانات|lorem ipsum/i.test(bodyText);
  const visibleLinks = Array.from(document.querySelectorAll("a[href]"))
    .filter(a => a.offsetParent !== null && !a.href.startsWith("javascript:") && !a.href.endsWith("#"))
    .map(a => ({
      zone: a.closest("header,nav") ? "header" : (a.closest("footer") ? "footer" : "body"),
      href: a.href,
      text: (a.innerText || a.getAttribute("aria-label") || "").trim().slice(0, 80)
    }));

  return {
    url: location.href,
    title: document.title,
    wordCount: mainText ? mainText.split(/\s+/).length : 0,
    fullWords: bodyText ? bodyText.split(/\s+/).length : 0,
    hasMain: Boolean(document.querySelector("main")),
    hasPlaceholder,
    headingsCount: headings.length,
    emptyHeadings,
    h6BeforeH1,
    unrenderedVueTemplates: bodyText.match(/\{\{[^}]+\}\}/g) || [],
    imgTotal: imgs.length,
    imgsBroken: imgs.filter(i => i.broken),
    imgsMissingAlt: imgs.filter(i => i.alt === null || i.alt.trim() === "").length,
    cwv: {
      ttfbMs: nav ? Math.round(nav.responseStart - nav.requestStart) : null,
      fcpMs: fcp ? Math.round(fcp.startTime) : null,
      lcpMs: window.__govCwv?.lcp ?? null,
      cls: Number((window.__govCwv?.cls ?? 0).toFixed(4)),
      loadMs: nav ? Math.round(nav.loadEventEnd - nav.startTime) : null
    },
    visibleLinksCount: visibleLinks.length,
    visibleLinks: visibleLinks.slice(0, 120)
  };
});

// Mobile viewport reload for true mobile LCP + horizontal overflow + floating widget collision check
await page.setViewportSize({ width: 390, height: 844 });
await page.goto(TARGET_URL, { waitUntil: "networkidle", timeout: 30000 });
await page.evaluate(() => {
  window.__govMobCwv = { lcp: null, cls: 0 };
  try {
    new PerformanceObserver((list) => {
      const entries = list.getEntries();
      if (entries.length) window.__govMobCwv.lcp = Math.round(entries[entries.length - 1].startTime);
    }).observe({ type: "largest-contentful-paint", buffered: true });
    new PerformanceObserver((list) => {
      for (const e of list.getEntries()) {
        if (!e.hadRecentInput) window.__govMobCwv.cls += e.value;
      }
    }).observe({ type: "layout-shift", buffered: true });
  } catch (_) {}
});
await page.waitForTimeout(1000);
const mobileShot = files.path("gov-mobile.png");
await page.screenshot({ path: mobileShot, fullPage: false });
const mobileChecks = await page.evaluate(() => {
  const overflow = document.documentElement.scrollWidth > window.innerWidth;
  const fixedEls = Array.from(document.querySelectorAll("*")).filter(el => {
    const st = getComputedStyle(el);
    return st.position === "fixed" && el.offsetWidth > 0 && el.offsetHeight > 0 && el.offsetWidth < 180;
  });
  const clickables = Array.from(document.querySelectorAll("a[href], button")).filter(el => el.offsetParent !== null);
  const collisions = [];
  for (const fx of fixedEls) {
    const fr = fx.getBoundingClientRect();
    for (const c of clickables) {
      if (fx.contains(c) || c.contains(fx)) continue;
      const cr = c.getBoundingClientRect();
      const overlap = !(fr.right <= cr.left || fr.left >= cr.right || fr.bottom <= cr.top || fr.top >= cr.bottom);
      if (overlap) {
        collisions.push({
          fixedEl: (fx.className || fx.id || fx.tagName).toString().slice(0, 50),
          overlaps: (c.innerText || c.getAttribute("aria-label") || c.tagName).trim().slice(0, 50)
        });
        if (collisions.length >= 10) break;
      }
    }
  }
  return {
    overflow,
    collisions,
    mobileCwv: {
      lcpMs: window.__govMobCwv?.lcp ?? null,
      cls: Number((window.__govMobCwv?.cls ?? 0).toFixed(4))
    }
  };
});

await page.close();
return { desktopShot, mobileShot, mobileChecks, audit };
