const { chromium } = require('/home/leoyim/.npm/_npx/0b9ff77863cb6e9f/node_modules/playwright');

async function check(page, label) {
  // 逐步滚动触发懒加载
  const h = await page.evaluate(() => document.documentElement.scrollHeight);
  for (let y = 0; y < h; y += 700) {
    await page.evaluate(v => window.scrollTo(0, v), y);
    await page.waitForTimeout(60);
  }
  await page.evaluate(() => window.scrollTo(0, 0));
  await page.waitForTimeout(500);
  const info = await page.evaluate(() => {
    const vw = window.innerWidth;
    const imgs = [...document.querySelectorAll('article img, .post-content img, figure img')].map(i => ({
      src: i.getAttribute('data-src') || i.getAttribute('src'),
      complete: i.complete, nw: i.naturalWidth, cw: Math.round(i.getBoundingClientRect().width),
    }));
    const tables = [...document.querySelectorAll('table')].map(t => {
      const r = t.getBoundingClientRect();
      const p = t.parentElement.getBoundingClientRect();
      return {rows: t.rows.length, w: Math.round(r.width), right: Math.round(r.right), vw, parentClass: t.parentElement.className, parentW: Math.round(p.width)};
    });
    const pres = [...document.querySelectorAll('pre')].filter(p => p.scrollWidth > p.clientWidth + 2).length;
    // 找出超出视口右边界的可见内容元素（排除有横向滚动容器的子元素）
    const offenders = [];
    for (const el of document.querySelectorAll('article *')) {
      const r = el.getBoundingClientRect();
      if (r.width > 0 && r.right > vw + 1) {
        let p = el.parentElement, inScroller = false;
        while (p && p !== document.body) {
          const s = getComputedStyle(p);
          if (['auto', 'scroll', 'hidden'].includes(s.overflowX)) { inScroller = true; break; }
          p = p.parentElement;
        }
        if (!inScroller) offenders.push({tag: el.tagName, cls: (el.className || '').toString().slice(0, 40), right: Math.round(r.right), text: (el.innerText || '').slice(0, 40)});
      }
    }
    return {vw, docW: document.documentElement.scrollWidth, bodyW: document.body.scrollWidth, imgs, tables, preOverflowCount: pres, offenders: offenders.slice(0, 15)};
  });
  console.log('==== ' + label + ' ====');
  console.log(JSON.stringify(info, null, 2));
}

(async () => {
  const browser = await chromium.launch({
    headless: true,
    executablePath: '/home/leoyim/.cache/ms-playwright/chromium-1234/chrome-linux64/chrome',
    args: ['--no-sandbox'],
  });
  const url = 'http://127.0.0.1:8765/google-colab-ml-news-classification/';
  let ctx = await browser.newContext({ viewport: { width: 1440, height: 1050 } });
  let page = await ctx.newPage();
  await page.goto(url, { waitUntil: 'networkidle' });
  await check(page, 'desktop 1440');
  await ctx.close();

  ctx = await browser.newContext({ viewport: { width: 390, height: 844 }, isMobile: true, deviceScaleFactor: 1 });
  page = await ctx.newPage();
  await page.goto(url, { waitUntil: 'networkidle' });
  await check(page, 'mobile 390');
  await page.screenshot({ path: '/mnt/e/WorkBuddy/2026-12-21-18-08-04/.workbuddy/build/shots/mobile_top.png' });
  await ctx.close();
  await browser.close();
})();
