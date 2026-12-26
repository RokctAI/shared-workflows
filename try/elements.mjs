import fs from "node:fs"; import { createRequire } from "node:module";
const req = createRequire("/tmp/t/package.json"); const { chromium } = req("playwright"); const sharp = req("sharp");
fs.mkdirSync("out/el", { recursive: true });
const b = await chromium.launch();
async function open(w) {
  const c = await b.newContext({ viewport: { width: w, height: 1000 }, deviceScaleFactor: 2, colorScheme: "light" });
  await c.addInitScript(() => { try { localStorage.setItem("theme", "light"); } catch {} });
  const p = await c.newPage(); await p.goto("https://usesticks.com/", { waitUntil: "load", timeout: 90000 });
  await p.waitForLoadState("networkidle", { timeout: 20000 }).catch(() => {});
  return p;
}
for (const w of [1100, 1200, 1280, 1366]) {
  const p = await open(w); const el = p.locator(".askcard").first(); await el.scrollIntoViewIfNeeded(); await p.waitForTimeout(2500);
  const r = await el.boundingBox(); console.log("ask", w, r.width, r.height);
  await sharp(await el.screenshot()).webp({ quality: 90 }).toFile(`out/el/ask-${w}.webp`); await p.close();
}
const p = await open(1440); const el = p.locator(".board:has(.feed)").first(); await el.scrollIntoViewIfNeeded(); await p.waitForTimeout(2500);
let n = 0;
for (let i = 0; i < 400 && n < 3; i++) {
  const y = await el.evaluate((e) => { const b = e.getBoundingClientRect(); return [...e.querySelectorAll(".pill.ask")].map((x) => { const r = x.getBoundingClientRect(); return (r.top + r.height / 2 - b.top) / b.height; }); });
  if (y.some((v) => v > 0.6 && v < 0.622)) { n++; await sharp(await el.screenshot()).webp({ quality: 90 }).toFile(`out/el/team-${n}.webp`); console.log("team", n, y.join(",")); await p.waitForTimeout(700); }
  await p.waitForTimeout(250);
}
await b.close();
