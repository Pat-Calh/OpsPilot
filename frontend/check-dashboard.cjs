const { chromium } = require('playwright'),
  assert = require('node:assert/strict'),
  path = require('node:path'),
  // The Python helper prints generated API responses. No live collector or server is required.
  states = JSON.parse(
    require('node:child_process').execFileSync(
      process.argv[2] || 'python',
      ['-m', 'backend.tests.dashboard_fixtures'],
      { encoding: 'utf8' },
    ),
  );
(async () => {
  const browser = await chromium.launch({
    channel: process.env.BROWSER_CHANNEL,
    headless: true,
  });
  let page;
  try {
    page = await browser.newPage();
    page.setDefaultTimeout(3500);
    const errors = [];
    page.on('pageerror', (e) => errors.push(e.message));
    await page.clock.install();
    let state = 'empty';
    // Serve the local build and the selected test snapshot for each intercepted request.
    await page.route('**/*', (route) => {
      let url = new URL(route.request().url());
      assert.equal(url.origin, 'http://127.0.0.1:8010');
      if (url.pathname === '/api/session')
        return route.fulfill({
          json: {
            username: 'fixture',
            role: 'admin',
            expires: Math.floor(Date.now() / 1000) + 28800,
          },
        });
      if (url.pathname === '/api/dashboard') {
        return state === 'offline'
          ? route.fulfill({ status: 503 })
          : route.fulfill({ json: states[state] });
      }
      if (url.pathname.includes('transition')) {
        assert.equal(route.request().postDataJSON().action, 'acknowledge');
        state = 'ack';
        return route.fulfill({ json: {} });
      }
      assert.match(url.pathname, /^\/(assets\/[\w.-]+)?$/);
      return route.fulfill({
        path: path.resolve(
          'frontend/dist',
          url.pathname === '/' ? 'index.html' : url.pathname.slice(1),
        ),
      });
    });
    const visible = async (s) =>
      page.getByText(s, { exact: false }).first().waitFor();
    const widthCheck = async (w) =>
      assert.equal(
        await page.evaluate(() => document.documentElement.scrollWidth),
        w,
        state + ' ' + w,
      );
    for (let width of [320, 390, 721, 768, 1440]) {
      await page.setViewportSize({ width, height: 940 });
      for (let [k, label] of Object.entries({
        empty: 'Awaiting first sample',
        fresh: 'Acknowledge incident',
        stale: 'Recovery unverified',
        recovered: 'Mark incident resolved',
        offline: 'Offline ·',
        synthetic: 'All host readings',
      })) {
        state = k;
        // Keep the recovered page open and advance one poll to simulate losing connectivity.
        if (k === 'offline') await page.clock.fastForward(15100);
        else await page.goto('http://127.0.0.1:8010/');
        await visible(label);
        await widthCheck(width);
        if (k === 'recovered') {
          await page.getByText('Investigate incident').click();
          await visible('Working hypothesis');
          await widthCheck(width);
          await visible('Trigger · CPU');
          await visible('Recovery · CPU');
          await visible('44%');
          await visible('40%');
          await visible('10%');
        }
        assert.equal(await page.locator('svg').count(), 3);
        if (['stale', 'offline', 'recovered'].includes(k))
          assert.equal(
            await page.locator('.primary').isEnabled(),
            k === 'recovered',
          );
        if (
          process.env.REVIEW_DIR &&
          k === 'recovered' &&
          [390, 1440].includes(width)
        )
          await page.screenshot({
            path: path.join(process.env.REVIEW_DIR, 'review-' + width + '.png'),
            fullPage: true,
          });
      }
      console.log(width, 'empty fresh stale recovered offline synthetic OK');
    }
    state = 'fresh';
    await page.goto('http://127.0.0.1:8010/');
    await page.locator('.primary').click();
    await visible('Mark incident resolved');
    assert(await page.locator('.primary').isDisabled());
    state = 'offline';
    await page.clock.fastForward(15100);
    await visible('Offline ·');
    state = 'recovered';
    await page.clock.fastForward(15100);
    await page.locator('.primary:enabled').waitFor();
    await page.getByRole('button', { name: /Audit log/ }).click();
    await visible('Incident activity');
    assert.deepEqual(errors, []);
    console.log('ack, guarded resolve, polling, offline retry and audit OK');
  } catch (error) {
    await require('./failure.cjs')(page, 'dashboard');
    throw error;
  } finally {
    await browser.close();
  }
})().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
