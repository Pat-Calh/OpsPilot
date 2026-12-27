// Start with a disposable synthetic app from backend.tests.check_access.
const { chromium } = require('playwright');
const assert = require('node:assert/strict');
(async () => {
  const browser = await chromium.launch({
    channel: process.env.BROWSER_CHANNEL,
  });
  const profile = process.argv[3];
  const touch = profile === 'touch';
  const viewport = { width: touch ? 390 : 1440, height: 850 };
  let p;
  try {
    p = await browser.newPage({ viewport, hasTouch: touch, isMobile: touch });
    const errors = [];
    p.on('pageerror', (error) => errors.push(error.message));
    // A narrow viewport alone still sends mouse events.
    const press = (target) => touch ? target.tap() : target.click();
    p.setDefaultTimeout(8000);
    const button = (name) => p.getByRole('button', { name, exact: true });
    const login = async (name) => {
      await button('Sign in').waitFor();
      await p.locator('input[name=username]').fill(name);
      await p.locator('input[name=password]').fill('fixture only password');
      await press(button('Sign in'));
      await button('Sign out').waitFor();
    };
    const width = async (n = viewport.width) => {
      await p.setViewportSize({ width: n, height: 850 });
      assert.equal(
        await p.evaluate(() => document.documentElement.scrollWidth),
        n,
      );
    };
    await p.goto('http://127.0.0.1:' + process.argv[2]);
    await width();
    await login('fixture');
    await button('Start simulation').waitFor();
    for (const n of [320, 390, 721, 768, 1440]) await width(n);
    await width();
    await p.selectOption('select[name=kind]', 'disk');
    await press(button('Start simulation'));
    await button('Recover now').waitFor();
    await width();
    const incident = p
      .locator('.incident')
      .filter({ hasText: 'Disk pressure' });
    await press(incident.getByText('Investigate incident'));
    await incident.getByText('Working hypothesis').waitFor();
    await width();
    const downloaded = p.waitForEvent('download');
    await press(incident.getByText('Download report'));
    const file = await downloaded;
    const text = require('node:fs').readFileSync(await file.path(), 'utf8');
    assert(
      text.includes('Disk pressure') &&
        text.includes('df -h /') &&
        !text.includes('fixture only password'),
    );
    await press(incident.locator('.primary'));
    await incident.getByText('Mark incident resolved').waitFor();
    assert(await incident.locator('.primary').isDisabled());
    await press(button('Recover now'));
    await press(incident.locator('.primary:enabled'));
    await incident.getByText('resolved', { exact: true }).waitFor();
    await width();
    await press(p.locator('.nav').filter({ hasText: 'Users' }));
    await p.locator('input[name=username]').fill('reader');
    await p.locator('input[name=password]').fill('fixture only password');
    await press(button('Create account'));
    await button('Disable').waitFor();
    for (const n of [320, 390, 721, 768, 1440]) await width(n);
    await width();
    await press(button('Sign out'));
    await login('reader');
    await p
      .getByText('Database connection pressure', { exact: true })
      .waitFor();
    assert.equal(await p.locator('.nav').count(), 2);
    assert.equal(await button('Start simulation').count(), 0);
    assert.equal(await button('Acknowledge incident').count(), 0);
    await press(button('Sign out'));
    await login('fixture');
    await press(p.locator('.nav').filter({ hasText: 'Users' }));
    await p.getByLabel('Role for reader').selectOption('operator');
    await button('Disable').click({ trial: true });
    await press(button('Sign out'));
    await login('reader');
    await press(button('Acknowledge incident'));
    await button('Mark incident resolved').waitFor();
    await press(button('Sign out'));
    await login('fixture');
    await press(p.locator('.nav').filter({ hasText: 'Audit log' }));
    await p.getByRole('cell', { name: 'reader' }).waitFor();
    await p.getByRole('cell', { name: 'simulation_started' }).waitFor();
    await width();
    assert.deepEqual(errors, []);
    console.log(profile,
      'Login, role navigation, user creation, promotion, acknowledgment, audit attribution and logout passed',
    );
  } catch (error) {
    await require('./failure.cjs')(p, profile);
    throw error;
  } finally {
    await browser.close();
  }
})().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
