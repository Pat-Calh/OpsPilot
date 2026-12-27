// Keep evidence limited to the rendered fixture. Never archive cookies or SQLite.
module.exports = async function captureFailure(page, profile) {
  if (!page || page.isClosed()) return;
  try {
    const { width, height } = page.viewportSize();
    const path = `browser-failures/${profile}-${width}x${height}.png`;
    await page.screenshot({
      path, fullPage: true, timeout: 5000,
      mask: [page.locator('input[type=password]')],
    });
    console.error('Failure screenshot saved to', path);
  } catch (error) {
    // Preserve the original failed assertion even if Chromium has crashed.
    console.error('Screenshot unavailable', error.message);
  }
};
