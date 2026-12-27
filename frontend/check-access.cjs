// Start with a disposable synthetic app from backend.tests.check_access.
const { chromium } = require('playwright');
const assert = require('node:assert/strict');
(async () => {
  const browser = await chromium.launch({
    channel: process.env.BROWSER_CHANNEL,
  });
  try {
    const p = await browser.newPage();
    p.setDefaultTimeout(8000);
    const button = (name) => p.getByRole('button', { name, exact: true });
    const login = async (name) => {
      await button('Sign in').waitFor();
      await p.locator('input[name=username]').fill(name);
      await p.locator('input[name=password]').fill('fixture only password');
      await button('Sign in').click();
      await button('Sign out').waitFor();
    };
    const width = async (n) => {
      await p.setViewportSize({ width: n, height: 850 });
      assert.equal(
        await p.evaluate(() => document.documentElement.scrollWidth),
        n,
      );
    };
    await p.goto('http://127.0.0.1:' + process.argv[2]);
    await width(320);
    await login('fixture');
    await button('Start simulation').waitFor();
    for (const n of [320, 390, 721, 768, 1440]) await width(n);
    await p.selectOption('select[name=kind]', 'disk');
    await button('Start simulation').click();
    await button('Recover now').waitFor();
    await width(320);
    const incident = p
      .locator('.incident')
      .filter({ hasText: 'Disk pressure' });
    await incident.getByText('Investigate incident').click();
    await incident.getByText('Working hypothesis').waitFor();
    await width(320);
    const downloaded = p.waitForEvent('download');
    await incident.getByText('Download report').click();
    const file = await downloaded;
    const text = require('node:fs').readFileSync(await file.path(), 'utf8');
    assert(
      text.includes('Disk pressure') &&
        text.includes('df -h /') &&
        !text.includes('fixture only password'),
    );
    await incident.locator('.primary').click();
    await incident.getByText('Mark incident resolved').waitFor();
    assert(await incident.locator('.primary').isDisabled());
    await button('Recover now').click();
    await incident.locator('.primary:enabled').click();
    await incident.getByText('resolved', { exact: true }).waitFor();
    await p.locator('.nav').filter({ hasText: 'Users' }).click();
    await p.locator('input[name=username]').fill('reader');
    await p.locator('input[name=password]').fill('fixture only password');
    await button('Create account').click();
    await button('Disable').waitFor();
    for (const n of [320, 390, 721, 768, 1440]) await width(n);
    await button('Sign out').click();
    await login('reader');
    await p
      .getByText('Database connection pressure', { exact: true })
      .waitFor();
    assert.equal(await p.locator('.nav').count(), 2);
    assert.equal(await button('Start simulation').count(), 0);
    assert.equal(await button('Acknowledge incident').count(), 0);
    await button('Sign out').click();
    await login('fixture');
    await p.locator('.nav').filter({ hasText: 'Users' }).click();
    await p.getByLabel('Role for reader').selectOption('operator');
    await button('Disable').click({ trial: true });
    await button('Sign out').click();
    await login('reader');
    await button('Acknowledge incident').click();
    await button('Mark incident resolved').waitFor();
    await button('Sign out').click();
    await login('fixture');
    await p.locator('.nav').filter({ hasText: 'Audit log' }).click();
    await p.getByRole('cell', { name: 'reader' }).waitFor();
    await p.getByRole('cell', { name: 'simulation_started' }).waitFor();
    console.log(
      'Login, role navigation, user creation, promotion, acknowledgment, audit attribution and logout passed',
    );
  } finally {
    await browser.close();
  }
})().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
