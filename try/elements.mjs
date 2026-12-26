import fs from "node:fs"; import path from "node:path"; import { createRequire } from "node:module";
const req = createRequire("/tmp/t/package.json"); const { chromium } = req("playwright"); const sharp = req("sharp");
const L = [
  ["sticks-approval", "https://usesticks.com/", "Tumi wants to send an email", 560, 685],
  ["sticks-team", "https://usesticks.com/", "Your team", 600, 613],
  ["polaris-calculator", "https://polaris.cortexagency.co/", "The legal maximum", 1160, 632],
  ["polaris-tracker", "https://polaris.cortexagency.co/", "Application sent", 291, 356],
  ["southriver-pricing", "https://southriver.cortexagency.co/", "Under 10 cases", 568, 555],
  ["telephony-menu", "https://telephony.cortexagency.co/", "The menu answers", 290, 375],
];
fs.mkdirSync("out/el", { recursive: true });
const b = await chromium.launch();
for (const [name, url, text, W, H] of L) {
  const c = await b.newContext({ viewport: { width: 1440, height: 1000 }, deviceScaleFactor: 2, colorScheme: name.startsWith("telephony") ? "dark" : "light" });
  await c.addInitScript((t) => { try { localStorage.setItem("theme", t); } catch {} }, name.startsWith("telephony") ? "dark" : "light");
  const p = await c.newPage();
  try {
    await p.goto(url, { waitUntil: "load", timeout: 90000 });
    await p.waitForLoadState("networkidle", { timeout: 20000 }).catch(() => {});
    for (let y = 0; y < 14000; y += 700) { await p.mouse.wheel(0, 700); await p.waitForTimeout(120); }
    const hits = await p.evaluate(([text, W, H]) => {
      const w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT); const out = [];
      while (w.nextNode()) { if (!w.currentNode.data.toLowerCase().includes(text.toLowerCase())) continue;
        for (let e = w.currentNode.parentElement; e && e !== document.body; e = e.parentElement) { const r = e.getBoundingClientRect(); out.push([Math.abs(r.width - W) + Math.abs(r.height - H), e, r.width, r.height]); } }
      out.sort((a, b) => a[0] - b[0]); if (!out[0]) return null; out[0][1].setAttribute("data-shot", "1");
      return out.slice(0, 4).map((o) => [o[0], o[1].tagName + "." + o[1].className, o[2], o[3]]);
    }, [text, W, H]);
    console.log(name, JSON.stringify(hits)); if (!hits) continue;
    const el = p.locator("[data-shot]").first(); await el.scrollIntoViewIfNeeded(); await p.waitForTimeout(2500);
    const png = await el.screenshot(); await sharp(png).webp({ quality: 90 }).toFile(`out/el/${name}.webp`);
  } catch (e) { console.log(name, "ERR", e.message.slice(0, 200)); }
  await c.close();
}
await b.close();
