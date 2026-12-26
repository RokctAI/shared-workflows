// Copyright 2026 ROKCT INTELLIGENCE (PTY) LTD
// Prints the CORTEX portfolio's A4 page (/portfolio/print, hosting_sdk 1.27.0)
// to a PDF of the version the deployed site serves. Run by portfolio-pdf.yml.
// Usage: node render_pdf.mjs <site-url> <version> <out.pdf>
//
// The page loads its "taken apart" pictures only when they are scrolled to,
// so a plain print has empty cards. Every picture is loaded and decoded
// first, and a page with a missing picture makes no PDF at all.
import { chromium } from "playwright";

const [site, version, out] = process.argv.slice(2);
const url = `${site.replace(/\/$/, "")}/portfolio/print`;
const fail = (why) => {
  console.error(`::error::${why}; no PDF made`);
  process.exit(1);
};

const browser = await chromium.launch();
const page = await browser.newPage();
let ok = false;
for (let i = 0; i < 3 && !ok; i++) {
  if (i) await new Promise((r) => setTimeout(r, 20000));
  try {
    await page.goto(`${url}?v=${Date.now()}`, { waitUntil: "networkidle", timeout: 60000 });
    ok = (await page.locator(`[data-portfolio-version="${version}"]`).count()) > 0;
  } catch {}
}
if (!ok) fail(`${url} does not serve version ${version}`);

await page.emulateMedia({ media: "print" });
const missing = await page.evaluate(async () => {
  await document.fonts.ready;
  const late = (ms) => new Promise((r) => setTimeout(() => r("late"), ms));
  const bad = [];
  await Promise.all(
    [...document.images].map(async (img) => {
      img.loading = "eager";
      const got = await Promise.race([img.decode().then(() => "ok", () => "bad"), late(60000)]);
      if (got !== "ok" || !img.naturalWidth) bad.push(img.alt || img.src);
    }),
  );
  return bad;
});
if (missing.length) fail(`pictures did not load (${missing.join(", ")})`);

// Paper has no scroll and no wide screen: fit what the page would cut off.
await page.addStyleTag({ content: ".pp .pp-page:last-child{break-after:auto}" });
const cut = await page.evaluate(() => {
  const MM = 96 / 25.4;
  // A taken-apart picture as large as fits between its callouts, in its own
  // shape, so the dots sit on the parts they point at.
  for (const spec of document.querySelectorAll(".pp .pf-spec")) {
    const pic = spec.querySelector(".pf-spec-pic");
    const [w, h] = pic.style.aspectRatio.split("/").map(Number);
    spec.style.flex = "none";
    spec.style.maxWidth = "none";
    spec.style.width = `${Math.min(140 * MM, (125 * MM * w) / h)}px`;
    for (const side of ["L", "R"]) {
      let floor = -Infinity;
      const texts = [...spec.querySelectorAll(`.pf-co-${side} .pf-co-text`)];
      texts.sort((a, b) => a.getBoundingClientRect().top - b.getBoundingClientRect().top);
      for (const t of texts) {
        const down = Math.max(0, floor - t.getBoundingClientRect().top);
        if (down) t.style.marginTop = `${down}px`;
        floor = t.getBoundingClientRect().bottom + 2 * MM;
      }
    }
  }
  // More pictures than two rows of four hold: more of them side by side.
  const over = (el) => el.scrollHeight > el.clientHeight + 1;
  for (const list of document.querySelectorAll(".pp .pp-apps")) {
    const sheet = list.closest(".pp-page");
    for (let n = 5; n <= 10 && over(sheet); n++) list.style.gridTemplateColumns = `repeat(${n},1fr)`;
  }
  return [...document.querySelectorAll(".pp .pp-page")].map((p, i) => (over(p) ? i + 1 : 0)).filter(Boolean);
});
if (cut.length) console.log(`::warning::more than fits on page ${cut.join(", ")}`);

await page.pdf({ path: out, format: "A4", printBackground: true, preferCSSPageSize: true });
await browser.close();
console.log(`wrote ${out}`);
