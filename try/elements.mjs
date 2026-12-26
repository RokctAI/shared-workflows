import fs from "node:fs"; import { createRequire } from "node:module";
const req = createRequire("/tmp/t/package.json"); const { chromium } = req("playwright");
fs.mkdirSync("out/pages", { recursive: true });
const b = await chromium.launch();
for (const w of [1440, 390]) for (const path of ["portfolio", "work"]) {
  const c = await b.newContext({ viewport: { width: w, height: 1000 }, colorScheme: "light", reducedMotion: "reduce" });
  await c.addInitScript(() => { try { localStorage.setItem("theme", "light"); } catch {} });
  const p = await c.newPage(); await p.goto(`https://cortexagency.co/${path}`, { waitUntil: "load", timeout: 90000 });
  await p.waitForLoadState("networkidle", { timeout: 20000 }).catch(() => {});
  const bad = await p.evaluate(async () => { const bad = []; for (const i of document.images) { i.loading = "eager"; try { await i.decode(); } catch { bad.push(i.src); } } return bad; });
  const h = await p.evaluate(() => document.documentElement.scrollHeight);
  for (let y = 0; y < h; y += 800) { await p.evaluate((y) => scrollTo(0, y), y); await p.waitForTimeout(150); }
  await p.evaluate(() => scrollTo(0, 0)); await p.waitForTimeout(800);
  await p.screenshot({ path: `out/pages/${path}-${w}.jpg`, type: "jpeg", quality: 80, fullPage: true });
  fs.writeFileSync(`out/pages/${path}-${w}.txt`, await p.evaluate(() => document.body.innerText));
  fs.writeFileSync(`out/pages/${path}-${w}.boxes.txt`, await p.evaluate(() => [...document.querySelectorAll("h1,h2,h3,b,img,section,figure")].map((e) => { const r = e.getBoundingClientRect(); return `${e.tagName} ${Math.round(r.x)},${Math.round(r.y)} ${Math.round(r.width)}x${Math.round(r.height)}`; }).join("\n")));
  console.log(path, w, h, "broken pictures:", bad.length, bad.join(" ")); await c.close();
}
await b.close();
