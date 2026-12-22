const { chromium } = require('/home/leoyim/.npm/_npx/0b9ff77863cb6e9f/node_modules/playwright');

(async () => {
  const browser = await chromium.launch({
    headless: true,
    executablePath: '/home/leoyim/.cache/ms-playwright/chromium-1234/chrome-linux64/chrome',
    args: ['--no-sandbox'],
  });
  const page = await browser.newPage({ viewport: { width: 1440, height: 1050 }, deviceScaleFactor: 1 });
  const errors = [];
  page.on('console', msg => { if (msg.type() === 'error') errors.push('console: ' + msg.text()); });
  page.on('pageerror', err => errors.push('pageerror: ' + err.message));
  page.on('requestfailed', req => errors.push('requestfailed: ' + req.url()));
  await page.goto('http://127.0.0.1:8765/google-colab-ml-news-classification/', { waitUntil: 'networkidle' });
  await page.waitForTimeout(800);
  const outDir = '/mnt/e/WorkBuddy/2026-12-21-18-08-04/.workbuddy/build/shots';
  require('fs').mkdirSync(outDir, { recursive: true });

  const info = await page.evaluate(() => {
    const imgs = [...document.querySelectorAll('.post-content img, article img')].map(i => ({
      src: i.getAttribute('src'), nw: i.naturalWidth, nh: i.naturalHeight,
      cw: Math.round(i.getBoundingClientRect().width), ch: Math.round(i.getBoundingClientRect().height),
    }));
    const overflow = [];
    for (const el of document.querySelectorAll('.post-content pre, .post-content table, .post-content figure, .post-content img')) {
      if (el.scrollWidth > el.clientWidth + 2) overflow.push({tag: el.tagName, cls: el.className, sw: el.scrollWidth, cw: el.clientWidth, text: (el.innerText || '').slice(0, 50)});
    }
    const tables = [...document.querySelectorAll('.post-content table')].map(t => ({sw: t.scrollWidth, cw: t.clientWidth, rows: t.rows.length}));
    return { title: document.title, height: document.documentElement.scrollHeight, imgs, overflow, tables };
  });
  console.log(JSON.stringify(info, null, 2));

  await page.screenshot({ path: outDir + '/00_top.png' });

  const targets = [
    ['01_setup', '1. 配置 Colab 环境'],
    ['02_datasets', '2. 获取并加载公开数据集'],
    ['03_preprocess', '3. 数据预处理'],
    ['04_train_a', '4. 模型训练与评估的完整流程'],
    ['04_train_b', '4.3 重拟合最终模型'],
    ['04_train_c', '4.4 看混淆矩阵与错例'],
    ['05_vis_a', '5. 可视化查看训练结果与指标'],
    ['05_vis_b', '5.2 图 2：行归一化混淆矩阵'],
    ['05_vis_c', '5.4 图 4：学习曲线'],
    ['06_agnews', '6. 换一份数据复跑'],
    ['07_save', '7. 保存模型与结果到 Google Drive'],
    ['08_faq', '8. 常见问题排查'],
  ];
  for (const [name, text] of targets) {
    const h = page.locator('h2, h3, h4').filter({ hasText: text }).first();
    if (await h.count() === 0) { console.log('missing heading:', text); continue; }
    await h.evaluate(el => el.scrollIntoView({ block: 'start' }));
    await page.evaluate(() => window.scrollBy(0, -90));
    await page.waitForTimeout(350);
    await page.screenshot({ path: `${outDir}/${name}.png` });
    console.log('shot', name, 'scrollY', await page.evaluate(() => Math.round(window.scrollY)));
  }
  console.log('errors:', JSON.stringify(errors, null, 2));
  await browser.close();
})();
