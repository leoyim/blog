const { chromium } = require('/home/leoyim/.npm/_npx/0b9ff77863cb6e9f/node_modules/playwright');
const fs = require('fs');

(async () => {
  const outDir = '/mnt/e/WorkBuddy/2026-12-21-18-08-04/.workbuddy/build/semantic/shots';
  fs.mkdirSync(outDir, { recursive: true });
  const url = 'http://127.0.0.1:8765/google-colab-bert-semantic-search/';
  const browser = await chromium.launch({
    headless: true,
    executablePath: '/home/leoyim/.cache/ms-playwright/chromium-1234/chrome-linux64/chrome',
    args: ['--no-sandbox'],
  });

  async function check(width, height, mobile, name) {
    const ctx = await browser.newContext({ viewport: { width, height }, isMobile: mobile, deviceScaleFactor: 1 });
    const page = await ctx.newPage();
    const errors = [];
    page.on('pageerror', e => errors.push('pageerror: ' + e.message));
    await page.goto(url, { waitUntil: 'domcontentloaded', timeout: 60000 });
    await page.waitForTimeout(1500);
    const h = await page.evaluate(() => document.documentElement.scrollHeight);
    for (let y = 0; y < h; y += 500) {
      await page.evaluate(v => window.scrollTo(0, v), y);
      await page.waitForTimeout(140);
    }
    await page.evaluate(() => window.scrollTo(0, 0));
    await page.waitForTimeout(1200);
    const info = await page.evaluate(() => {
      const vw = window.innerWidth;
      const imgs = [...document.querySelectorAll('article img, figure img')].map(i => ({
        src: i.getAttribute('data-src') || i.getAttribute('src'), complete: i.complete, nw: i.naturalWidth, cw: Math.round(i.getBoundingClientRect().width),
      }));
      const pres = [...document.querySelectorAll('pre')].filter(p => p.scrollWidth > p.clientWidth + 2).length;
      const dataTables = [...document.querySelectorAll('.table-wrapper > table')].filter(t => !t.closest('.highlight')).map(t => ({rows: t.rows.length, w: Math.round(t.getBoundingClientRect().width), parentW: Math.round(t.parentElement.getBoundingClientRect().width)}));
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
      return {vw, docW: document.documentElement.scrollWidth, height: document.documentElement.scrollHeight, imgs, preOverflowCount: pres, dataTables: dataTables.slice(0, 12), offenders: offenders.slice(0, 10)};
    });
    console.log('==== ' + name + ' ====');
    console.log(JSON.stringify(info, null, 2));
    console.log('pageerrors:', JSON.stringify(errors));
    if (!mobile) {
      await page.screenshot({ path: outDir + '/00_top.png' });
      const targets = [
        ['01_why', '本地实测环境'],
        ['02_data', '2. 准备训练与评测数据'],
        ['03_encoder', '3. 把 BERT 变成双塔编码器'],
        ['04_baseline', '4. 先测基线'],
        ['05_train', '5. 用 in-batch negatives 微调 BERT'],
        ['06_result', '5.2 微调后的检索效果'],
        ['07_loss', '6.1 图 1：对比学习 loss 曲线'],
        ['08_metrics', '6.2 图 2：微调前后四项指标'],
        ['09_margin', '6.3 图 3：相似度 margin'],
        ['10_map', '6.4 图 4：t-SNE 语义地图'],
        ['11_demo', '8. 搭一个迷你语义搜索引擎'],
        ['12_faq', '9. 常见问题与排错'],
      ];
      for (const [shot, text] of targets) {
        const hd = page.locator('h2, h3, h4').filter({ hasText: text }).first();
        if (await hd.count() === 0) { console.log('missing heading:', text); continue; }
        await hd.evaluate(el => el.scrollIntoView({ block: 'start' }));
        await page.evaluate(() => window.scrollBy(0, -90));
        await page.waitForTimeout(350);
        await page.screenshot({ path: `${outDir}/${shot}.png` });
        console.log('shot', shot, 'scrollY', await page.evaluate(() => Math.round(window.scrollY)));
      }
    } else {
      await page.screenshot({ path: outDir + '/mobile_top.png' });
    }
    await ctx.close();
  }

  await check(1440, 1050, false, 'desktop 1440');
  await check(390, 844, true, 'mobile 390');
  await browser.close();
})();
