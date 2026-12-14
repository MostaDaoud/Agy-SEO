// Reusable SEO-Gov Paginated Google `site:<domain>` Harvester + Chrome Reachability Check
// Replace TARGET_DOMAIN before running via `browse execute`.
const TARGET_DOMAIN = "ars.gov.sa";

const seen = new Set();
const allItems = [];
let resultStats = "";
let pagesChecked = 0;

for (let start = 0; start <= 250; start += 10) {
  const url = `https://www.google.com/search?q=${encodeURIComponent("site:" + TARGET_DOMAIN)}&start=${start}&filter=0`;
  await page.goto(url, { waitUntil: "domcontentloaded", timeout: 25000 });
  await page.waitForTimeout(1200);

  if (page.url().includes("/sorry/") || (await page.locator("iframe[src*='recaptcha']").count()) > 0) {
    await handoff(`Google requested verification during site:${TARGET_DOMAIN} pagination. Complete it and click Continue.`);
    await page.waitForTimeout(1500);
  }

  const pageData = await page.evaluate((dom) => {
    const stats = document.querySelector("#result-stats")?.innerText || "";
    const items = [];
    for (const a of document.querySelectorAll("#search a[href]")) {
      const h3 = a.querySelector("h3");
      if (!h3) continue;
      const href = a.href;
      if (!href.includes(dom) || href.includes("google.com")) continue;
      items.push({ href, title: h3.innerText.trim() });
    }
    return { stats, items, hasNext: Boolean(document.querySelector("#pnnext")) };
  }, TARGET_DOMAIN);

  if (start === 0 && pageData.stats) resultStats = pageData.stats;
  pagesChecked++;

  let added = 0;
  for (const it of pageData.items) {
    if (!seen.has(it.href)) {
      seen.add(it.href);
      allItems.push({ page: pagesChecked, ...it });
      added++;
    }
  }
  if (pageData.items.length === 0 || (!pageData.hasNext && added === 0)) break;
}

const urls = allItems.map(i => i.href);
const baseOrigin = `https://${TARGET_DOMAIN}`;
const sameOrigin = urls.filter(u => u.startsWith(baseOrigin + "/") || u === baseOrigin);
const crossOrigin = urls.filter(u => !sameOrigin.includes(u));

await page.goto(baseOrigin + "/", { waitUntil: "domcontentloaded", timeout: 25000 });
const sameResults = [];
for (let b = 0; b < sameOrigin.length; b += 40) {
  const batch = sameOrigin.slice(b, b + 40);
  const chunkRes = await page.evaluate(async (list) => {
    const out = [];
    for (let i = 0; i < list.length; i += 10) {
      const chunk = list.slice(i, i + 10);
      const res = await Promise.all(chunk.map(async (u) => {
        const ctrl = new AbortController();
        const timer = setTimeout(() => ctrl.abort(), 8000);
        try {
          const r = await fetch(u, { signal: ctrl.signal, redirect: "follow" });
          clearTimeout(timer);
          return { url: u, finalUrl: r.url, status: r.status };
        } catch (e) {
          clearTimeout(timer);
          return { url: u, finalUrl: u, status: 0, err: String(e).slice(0, 80) };
        }
      }));
      out.push(...res);
    }
    return out;
  }, batch);
  sameResults.push(...chunkRes);
}

const crossResults = [];
for (const u of crossOrigin) {
  try {
    const resp = await page.goto(u, { waitUntil: "commit", timeout: 6000 });
    await page.waitForTimeout(700);
    const finalUrl = page.url();
    crossResults.push({ url: u, finalUrl, status: resp ? resp.status() : 0 });
  } catch (e) {
    crossResults.push({ url: u, finalUrl: u, status: 0, err: String(e).slice(0, 80) });
  }
}

await page.close();
return { resultStats, pagesChecked, totalUniqueIndexed: allItems.length, items: allItems, reachability: [...sameResults, ...crossResults] };
