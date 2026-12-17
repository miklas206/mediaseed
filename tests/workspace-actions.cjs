// Use the same entry points as a person switching between the phone and desktop.
async function openView(page, name) {
  await page.locator('#workspace').waitFor();
  const tab = page.locator('[data-view="' + name + '"]');
  if (!await tab.isVisible()) await page.locator('.app-navigation-toggle').click();
  await tab.click();
}

async function openFilters(page) {
  const button = page.locator('#show-torrent-filters');
  if (await button.isVisible() && await button.getAttribute('aria-expanded') === 'false') await button.click();
}

async function openSelection(page) {
  const panel = page.locator('#torrent-action-panel');
  await panel.waitFor();
  const toggle = panel.locator('.selection-toggle');
  if (await toggle.isVisible() && await toggle.getAttribute('aria-expanded') === 'false') await toggle.click();
  await panel.locator('#torrent-action-fields').waitFor();
}

module.exports = {openView, openFilters, openSelection};
