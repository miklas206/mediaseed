// Real browser and static assets, fully intercepted synthetic API. No media or external traffic.
const { chromium, webkit, expect: baseExpect } = require(process.env.PLAYWRIGHT_MODULE || '@playwright/test');
const expect = baseExpect.configure({ timeout: 20000 });
const { openView } = require('./workspace-actions.cjs');
const assert = require('node:assert/strict');
const path = require('node:path');
const fs = require('node:fs');
const root = path.resolve(__dirname, '../mediaseed/static');
const origin = 'https://conversion.invalid';
const csp =
  process.env.MEDIASEED_TEST_CSP ||
  "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; media-src 'self' blob:; connect-src 'self'; frame-ancestors 'none'";
const themes = [
  'midnight-glass',
  'soft-orbit',
  'precision-terminal',
  'floating-layers',
  'edge-signal',
  'classic',
  'light',
  'duck-pond',
];
const filename = 'Test.' + 'A'.repeat(113) + '.mkv';
const engine = process.env.BROWSER || 'chromium',
  language = process.env.LANGUAGE || 'da';
const G = 2 ** 30;
function testData() {
  const files = Array.from({ length: 7 }, (_, i) => ({
    hash: String(i + 1).repeat(40),
    index: 0,
    title: 'Film ' + (i + 1),
    name: i === 0 ? filename : 'Film ' + (i + 1) + '.mkv',
    originalBytes: 39 * G,
    estimatedBytes: 24 * G,
    savingBytes: 15 * G,
    savingLowBytes: 14 * G,
    savingHighBytes: 16 * G,
    currentMbps: 79,
    quality: {videoBps: 68.98e6, sizes: {20: 25 * G, 30: 35 * G, 40: 45 * G}, mainAudio: 'Dolby TrueHD Atmos 7.1', extraBps: 640000},
    codec: 'hevc',
    recommended: true,
  }));
  const jobs = [
    'encoding',
    'queued',
    'complete',
    'complete',
    'error',
    'cancelled',
    'complete',
    'complete',
  ].map((status, i) => ({
    id: i + 1,
    name: 'Film ' + (i + 1),
    status,
    bitrate: 30,
    queuePosition: i === 1 ? 1 : null,
    fileCount: 1,
    progress: 0,
    potentialSavingBytes: 15 * G,
    destination: '/film/' + filename,
  }));
  Object.assign(jobs[2], {audioVerified: true, backupCount: 1,
    measured: [{videoBps: 29700000, sourceVideoBps: 58000000, totalBps: 36000000, backupAdded: true}]});
  jobs[0].progress = 31;
  jobs[0].currentFile = filename;
  jobs[3].originalRemoval = { status: 'removed' };
  jobs[7].convertedRemoval = { status: 'removed' };
  return {
    files,
    jobs,
    writes: [],
    errors: [],
    role: 'administrator',
    ready: true,
    empty: false,
    failHash: null,
    storage: {
      defaultLocation: 'movies',
      locations: [
        { id: 'movies', label: 'Film' },
        { id: 'converted-movies', label: 'H.265' },
      ].map((loc) => ({ ...loc, writable: true, available: true })),
    },
  };
}
async function intercept(page, data) {
  page.on('pageerror', (e) => data.errors.push(e.message));
  await page.route('**/*', async (route) => {
    const request = route.request(),
      url = new URL(request.url()),
      q = url.searchParams;
    if (url.origin !== origin) {
      data.errors.push('Unexpected request: ' + url.origin);
      return route.abort();
    }
    if (!url.pathname.startsWith('/api/')) {
      const file = path.resolve(
        root,
        url.pathname === '/' ? 'index.html' : url.pathname.replace(/^\/static\//, ''),
      );
      if (!file.startsWith(root + path.sep) || !fs.existsSync(file)) return route.fulfill({ status: 404 });
      return route.fulfill({ path: file, headers: { 'content-security-policy': csp } });
    }
    const key = url.pathname.slice(5);
    if (/^covers\/[a-f0-9]{64}$/.test(key))
      return route.fulfill({ path: path.join(root, 'mediaseed.svg') });
    const post = request.method() !== 'GET',
      body = request.postData() ? request.postDataJSON() : null;
    if (post) data.writes.push({ key, body });
    const reply = (json) => route.fulfill({ json });
    switch (key) {
      case 'auth/status':
        return reply({ needsSetup: false });
      case 'auth/me':
        return reply({ role: data.role, language, username: 'test', csrf: 'test', viewScope: 'qa' });
      case 'dashboard':
        return reply({
          torrents: [],
          queue: { active: 0, waiting: 0 },
          runtime: { ready: false, downloadsEnabled: false },
        });
      case 'client':
        return reply({ name: 'qBittorrent', version: 'test' });
      case 'activity':
        return reply({ entries: [] });
      case 'recovery/settings':
        return reply({ accounts: [], trackers: [], onlyFree: true, sharePrivate: false });
      case 'storage':
        return reply(data.storage);
      case 'conversions':
        if (post && body.torrent_hash === data.failHash) {
          data.failHash = null;
          return route.fulfill({ status: 409, json: { detail: 'Try again' } });
        }
        if (post) return reply({ id: 'added' });
        return reply({
          ready: data.ready,
          reason: data.ready ? '' : 'Offline',
          jobs: data.jobs, serverTime: 10000,
          capabilities: ['conversion-options-v1', 'conversion-audio-v2','ac3-backup-v2', 'audio-copy-sha256'],
        });
      case 'conversions/preferences':
        return reply({ release_tag: 'Test', bitrate: 30, options: { dolby_vision: false } });
      case 'conversions/recommendations':
        return reply({
          scanned: !data.empty,
          total: data.files.length,
          rows: data.empty ? [] : data.files.map((f) => ({ ...f, targetMbps: Number(q.get('bitrate')) })),
        });
      case 'conversions/pcs':
        return reply({ devices: [] });
      case 'conversions/subtitles':
        return reply({ drafts: [] });
      case 'conversions/mux/recommendations':
        return reply({ ready: true, rows: [] });
      case 'conversions/library': {
        const rows = data.files.map((f) => ({
          id: f.hash,
          name: f.name,
          film: f.film,
          folder: 'Film',
          bytes: 39 * G,
          header: { totalBps: 42e6, sizes: {20: 17 * G, 30: 24 * G, 40: 32 * G}, extraBps: 0, videoBps: 32e6, codec: 'hevc', height: 2160 },
        }));
        const failed = q.get('view') === 'queued';
        return reply({
          rows: failed ? [{ ...rows[4], state: 'failed' }] : rows,
          ready: true,
          at: 1771111111,
          rules: [],
          page: 1,
          pages: 1,
          matches: failed ? 1 : rows.length,
          counts: { failed: 1, skipped: 0, queued: 0, remaining: rows.length, complete: 0 },
        });
      }
      default:
        if (key.includes('/quality/'))
          return reply({name: filename, size: 39 * G, quality: {videoBps: 58e6, sizes: {20: 17 * G, 30: 24 * G, 40: 32 * G}, mainAudio: 'FLAC 2.0', extraBps: 256000, backupLabel: 'AC-3 2.0 · 256 kbit/s'}});
        if (key.startsWith('conversions/torrents/'))
          return reply({
            name: 'Film 1', qualityAvailable: true,
            files: data.pack || [{ index: 0, name: filename, size: 39 * G }],
            destinationStorage: { location: 'converted-movies', folder: '' },
          });
        if (post) data.errors.push('Unexpected write ' + key);
        return reply([]);
    }
  });
}
async function geometry(page, description) {
  // Wait for finite transitions to end before measuring untransformed bounds.
  await page.evaluate(async () => {
    const panel = document.querySelector('dialog[open]') || document.getElementById('conversions');
    await Promise.allSettled(
      panel
        .getAnimations({ subtree: true })
        .filter((a) => a.playState === 'running' && a.effect.getTiming().iterations === 1)
        .map((a) => a.finished),
    );
  });
  const errors = await page.evaluate(() => {
    const errors = [];
    if (document.documentElement.scrollWidth > innerWidth + 1) errors.push('document overflow');
    const root = document.querySelector('dialog[open]') || document.getElementById('conversions');
    if (root.scrollWidth > root.clientWidth + 1) errors.push('panel overflow');
    for (const node of root.querySelectorAll('button, summary, select, input:not([type=hidden])')) {
      const r = node.getBoundingClientRect();
      if (
        !r.width ||
        !r.height ||
        (node.closest('details:not([open])') && !node.matches('details:not([open]) > summary'))
      )
        continue;
      if (r.left < -1 || r.right > innerWidth + 1) errors.push('outside: ' + (node.id || node.tagName));
      if (node.matches('.cl-subtitles') && r.height > 52) errors.push('subtitle button wrapped');
      if (node.matches('button, summary') && node.scrollWidth > node.clientWidth + 2)
        errors.push('clipped: ' + node.textContent.substring(0, 40));
    }
    return errors;
  });
  assert.deepEqual(errors, [], description + ' ' + errors.join(', '));
}
async function onScreen(locator) {
  await expect
    .poll(
      () =>
        locator.evaluate((el) => {
          const r = el.getBoundingClientRect();
          const top = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
          return Boolean(top && el.contains(top));
        }),
      { timeout: 5000 },
    )
    .toBe(true);
}
async function aligned(page, view) {
  const selected = page.locator('#conversions [role=tab][aria-selected=true]');
  await expect(selected).toHaveAttribute('data-conversion-view', view);
  await expect(selected).toHaveAttribute('tabindex', '0');
  await expect(page.locator('#conversions [role=tabpanel]:visible')).toHaveCount(1);
  await expect
    .poll(() =>
      selected.evaluate((tab) => {
        const box = tab.getBoundingClientRect(),
          pill = tab.parentElement.querySelector('.t-tabs-pill').getBoundingClientRect();
        return Math.max(
          Math.abs(box.left - pill.left),
          Math.abs(box.width - pill.width),
          Math.abs(box.height - pill.height),
        );
      }),
    )
    .toBeLessThan(1.6);
  await onScreen(selected);
}
async function packScenario(page, data, width) {
  const l = (s) => page.locator(s);
  const years = [2007, 2009, 2011, 2014, 2017];
  const indexes = [2, 20, 14, 8, 26];
  const names = ['Night Sky', 'Moonrise', 'The View from the Other Side of the Moon', 'Planets', 'North Star'];
  const files = indexes.map((index, i) => ({
    ...data.files[0],
    title: 'Night.Sky.PENTALOGY.NORDiC.REMUX.2160p.DV.HDR',
    index,
    name: 'Set/' + names[i].replaceAll(' ', '.') + '.' + years[i] + '.2160p.x265.mkv',
    film: {
      displayTitle: names[i], releaseYear: years[i], position: i + 1, count: 5, chronological: true,
      cover: '/api/covers/' + String(i + 1).repeat(64), cover_source: 'TMDB',
      cover_link: 'https://www.themoviedb.org/movie/' + (i + 1),
    },
    size: 39 * G, duration: 8100, savingBytes: (7 + i) * G,
  }));
  data.pack = files;
  data.files = [...files].reverse();
  data.jobs[0].film = files[0].film;
  data.jobs[0].fileCount = 5;
  data.jobs[0].filmOrder = files.map((row) => row.film);
  await intercept(page, data);
  await page.goto(origin, { waitUntil: 'domcontentloaded' });
  await openView(page, 'conversions');
  const list = l('#conversion-recommendations article');
  const dates = l('#conversion-recommendations .cv-year');
  await expect(dates).toHaveText(years.map(String));
  await expect(list.first().locator('.cv-cover img')).toBeVisible();
  await expect(list.nth(1).locator('.cv-number')).toHaveText(language === 'da' ? '2 af 5' : '2 of 5');
  await geometry(page, 'film package');
  const query = l('#conversion-advice-search');
  await query.fill('moonrise 2009');
  await expect(list).toHaveCount(1);
  await list.first().locator('summary').click();
  await expect(list.first().locator('a')).toHaveAttribute('href', files[1].film.cover_link);
  await expect(list.first().locator('details')).toContainText(files[1].name);
  await list.first().locator('button').click();
  const dialog = l('#media-conversion-dialog');
  await expect(dialog.locator('.cv-year')).toHaveText(years.map(String));
  await expect(dialog.locator('.conversion-file input:checked')).toHaveValue('20');
  await geometry(page, 'pack choices');
  const gaps = await dialog.locator('.conversion-file').evaluateAll((files) => {
    const rects = files.map((row) => {
      const blocks = [...row.querySelectorAll('input,.cv-film strong,.cv-film-facts,.cv-cover')].map((el) => el.getBoundingClientRect());
      return { top: Math.min(...blocks.map((r) => r.top)), bottom: Math.max(...blocks.map((r) => r.bottom)) };
    });
    return rects.slice(1).map((r, i) => r.top - rects[i].bottom);
  });
  assert(gaps.every((gap) => gap >= 8), 'The poster and the next video must be separated ' + gaps);
  await page.keyboard.press('Escape');
  await query.fill('night sky pentalogy');
  await expect(list).toHaveCount(5);
  const sort = l('#conversion-advice-sort');
  await sort.selectOption('saving');
  await expect(dates).toHaveText([...years].reverse().map(String));
  for (const i of [1, 0, 3, 4, 2]) await list.nth(i).locator('input').check();
  await sort.selectOption('title');
  await expect(list.first().locator('.cv-film strong')).toHaveText('Moonrise');
  await sort.selectOption('year');
  await expect(dates).toHaveText(years.map(String));
  await expect(l('#conversion-recommendations :checked')).toHaveCount(5);
  await l('#conversion-queue-selected').click();
  const review = l('.cv-editor[open] .cv-review');
  await expect(review.locator('.cv-year')).toHaveText(years.map(String));
  await expect(review).toHaveAttribute('open', '');
  await expect(review.locator('.cv-quality')).toHaveCount(5);
  await expect(review.locator('.cv-quality').first()).toContainText('Dolby TrueHD Atmos 7.1 · + AC-3 5.1');
  await geometry(page, 'review order');
  if (process.env.QUALITY_SHOTS) {
    await page.screenshot({path: path.join(process.env.QUALITY_SHOTS, 'review-' + width + '.png')});
  }
  assert.deepEqual(data.writes, []);
  await l('.cv-editor[open] [type=submit]').click();
  await aligned(page, 'queue');
  assert.deepEqual(data.writes.map((w) => w.body.indexes), [indexes]);
  await l('#conversion-active .conversion-job-details > summary').click();
  await expect(l('#conversion-active .cv-job-order li')).toHaveCount(5);
  await geometry(page, 'queue order');
  await l('#cv-tab-library').click();
  await l('#cl-sort').selectOption('year');
  await expect(l('#cl-rows .cv-year').first()).toBeVisible();
  await geometry(page, 'library posters');
  assert.deepEqual(data.errors, []);
  assert.deepEqual(await page.evaluate(() => window.violations), []);
  console.log(engine, language, width, 'ordered package passed');
}

async function scenario(browser, width, nav) {
  const data = testData();
  const page = await browser.newPage({
    viewport: { width, height: width < 760 ? 844 : 940 },
    hasTouch: width <= 760,
    isMobile: width <= 760,
    locale: language === 'da' ? 'da-DK' : 'en-GB',
  });
  const l = (selector) => page.locator(selector),
    click = (selector) => l(selector).click();
  const view = async (name) => {
    await click('#cv-tab-' + name);
    await aligned(page, name);
  };
  const refresh = async () => {
    await page.evaluate(() => window.dispatchEvent(new Event('conversion-refresh')));
  };
  const escape = async () => {
    await page.keyboard.press('Escape');
    await expect(l('dialog[open]')).toHaveCount(0);
  };
  page.setDefaultTimeout(45000);
  await page.addInitScript((layout) => {
    localStorage.setItem('mediaseed.navigation.v1', layout);
    window.EventSource = class extends EventTarget {
      close() {}
    };
    window.violations = [];
    document.addEventListener('securitypolicyviolation', (e) =>
      window.violations.push([e.violatedDirective, e.blockedURI, e.sourceFile, e.lineNumber]),
    );
  }, nav);
  try {
    if (process.env.FILM_PACKAGE === '1') {
      await packScenario(page, data, width);
      return;
    }
    await intercept(page, data);
    await page.goto(origin, { waitUntil: 'domcontentloaded', timeout: 45000 });
    await openView(page, 'conversions');
    await l('#conversion-recommendations article').first().waitFor();
    await expect(l('html')).toHaveAttribute('data-app-navigation', width <= 760 ? 'topbar' : nav);
    await aligned(page, 'find');
    await geometry(page, 'find');
    await expect(l('header.topbar > .brand:first-child')).toBeVisible();
    if (nav === 'topbar') {
      await expect(l('header.topbar > #app-navigation')).toBeVisible();
    }
    const header = l('#conversions > .cv-header');
    await expect(header.locator('[role="tablist"] > [role="tab"]')).toHaveCount(4);
    const strip = await header.locator('[role="tablist"]').boundingBox();
    const update = await header.locator('#conversion-refresh').boundingBox();
    const title = await header.locator('h1').boundingBox();
    if (width <= 760) {
      expect(strip.y).toBeGreaterThanOrEqual(update.y + update.height + 7);
      expect(strip.height).toBeLessThan(51);
      expect(strip.height).toBeGreaterThanOrEqual(44);
      expect(title.x + title.width).toBeLessThanOrEqual(update.x - 7);
    } else if (width >= 1440) {
      expect(strip.x).toBeGreaterThanOrEqual(title.x + title.width + 7);
      expect(strip.x + strip.width).toBeLessThanOrEqual(update.x - 7);
    }
    await expect(l('#cv-selection')).toBeHidden();
    assert(
      await l('.conversion-navigation .t-tabs-pill').evaluate((node) =>
        getComputedStyle(node)
          .transitionDuration.split(',')
          .some((t) => parseFloat(t) > 0),
      ),
    );
    const first = l('#conversion-recommendations article').first();
    const last = l('#conversion-recommendations article').last();
    await first.locator('input').check();
    await expect(l('#cv-selection')).toBeVisible();
    await geometry(page, 'selection');
    const edit = l('#conversion-recommendations article > button');
    const clearance = (button) =>
      button.evaluate((el) => {
        const bar = document.getElementById('cv-selection').getBoundingClientRect();
        return bar.top - el.getBoundingClientRect().bottom;
      });
    if (width === 390 && nav === 'topbar' && language === 'da') {
      const gap = await clearance(edit.nth(1));
      assert(gap >= 8, 'Second settings button needs space above selection bar, got ' + gap);
    }
    await edit.nth(2).evaluate((el) => {
      el.focus();
      el.scrollIntoView({ block: 'nearest', behavior: 'instant' });
    });
    await onScreen(edit.nth(2));
    assert((await clearance(edit.nth(2))) >= 8, 'Focused settings button touches selection bar');
    await last.evaluate((e) => e.scrollIntoView({ block: 'center' }));
    await onScreen(l('#conversion-queue-selected'));
    if (width <= 760) {
      // A real tap must not move the underlying list. Locator.click() would
      // automatically scroll the sticky header into view before dispatch.
      const menu = l('.app-navigation-toggle');
      const shortcuts = l('#app-view-shortcuts');
      const top = await page.evaluate(() => scrollY);
      const box = await menu.boundingBox();
      assert((await l('.topbar').boundingBox()).height <= 64);
      assert((await l('.conversion-navigation').boundingBox()).y < 0);
      await page.touchscreen.tap(box.x + 14, box.y + 22);
      await expect(shortcuts.locator('button')).toHaveCount(4);
      const main = l('#app-more-panel > .app-destinations');
      await expect(main).toBeVisible();
      assert(await shortcuts.evaluate(el => el.previousElementSibling?.classList.contains('app-destinations')));
      const mainBox = await main.boundingBox();
      assert((await shortcuts.boundingBox()).y >= mainBox.y + mainBox.height + 8,
        'Main navigation must appear above the separate conversion shortcuts');
      await onScreen(shortcuts.locator('button').last());
      if (process.env.NFO_SHOTS && engine === 'chromium') {
        await page.screenshot({animations:'disabled',path:path.join(process.env.NFO_SHOTS, 'menu-' + width + '.png')});
      }
      await menu.focus();
      await page.keyboard.press('Tab');
      await expect(main.locator('button:visible').first()).toBeFocused();
      const labelFits = await menu.evaluate((button) => {
        const bounds = button.getBoundingClientRect();
        const lines = button.querySelectorAll('.app-menu-title > *');
        return lines.length === 2 && [...lines].every((line) => {
          const rect = line.getBoundingClientRect();
          return rect.width > 0 && rect.right <= bounds.right - 8 &&
            rect.left >= bounds.left + 8 && line.scrollWidth <= line.clientWidth + 1;
        });
      });
      assert(labelFits, 'The open menu needs readable labels with room for its outline');
      await expect(shortcuts.locator('[aria-current=page]')).toHaveText(await l('#cv-tab-find').textContent());
      await escape();
      await expect(menu).toBeFocused();
      await expect(shortcuts).toBeHidden();
      assert(Math.abs((await page.evaluate(() => scrollY)) - top) <= 1);
      await page.touchscreen.tap(box.x + 14, box.y + 22);
      const library = shortcuts.locator('[aria-controls=conversion-library-panel]');
      await onScreen(library);
      const entry = await library.boundingBox();
      await page.touchscreen.tap(entry.x + 20, entry.y + 20);
      await expect(shortcuts).toBeHidden();
      await expect(menu).toContainText(language === 'da' ? 'Bibliotek' : 'Library');
      await aligned(page, 'library');
      assert.equal(await page.evaluate(() => scrollY), 0);
    } else {
      await onScreen(l('#cv-tab-library'));
      await view('library');
    }
    await l('#cl-rows article').first().waitFor();
    await onScreen(l('#cl-scan'));
    await geometry(page, 'library');
    const skip = l('#cl-rows .cl-skip').first();
    const placement = () =>
      skip.evaluate((el) =>
        [el, el.nextElementSibling].map((button) => [button.offsetLeft, button.offsetTop]).flat(),
      );
    const before = await placement();
    await skip.click();
    await expect(skip).toHaveAttribute('aria-expanded', 'true');
    await expect(l('.cl-skip-options').first()).toBeVisible();
    await geometry(page, 'skip options');
    assert.deepEqual(await placement(), before, 'Skip and subtitles stay put');
    await skip.focus();
    await page.keyboard.press('Escape');
    await expect(skip).toBeFocused();
    await expect(skip).toHaveAttribute('aria-expanded', 'false');
    await l('#cl-rows input').first().check();
    await click('#cl-pick-link');
    await expect(l('#cl-dialog')).toBeVisible();
    await expect(l('#cl-back')).toBeFocused();
    await expect(l('#cl-review li')).toHaveCount(1);
    await expect(l('#cl-review li')).toBeVisible();
    await expect(l('#cl-review li')).toContainText(filename);
    await expect(l('#cl-review li .cv-quality')).toContainText('32 →');
    await onScreen(l('#cl-output'));
    await geometry(page, 'library settings');
    await click('#cl-back');
    await expect(l('#cl-dialog')).toBeHidden();
    await expect(l('#cl-rows input').first()).toBeChecked();
    await click('#cl-clear');
    await expect(l('#cl-selection')).toBeHidden();
    await click('#cl-counts [data-state=queued]');
    await l('#cl-rows button').first().click();
    await aligned(page, 'history');
    await expect(l('#conversion-history-filters')).toHaveValue('issues');
    await expect(l('#conversion-completed article')).toHaveCount(2);
    await l('#conversion-history-filters').selectOption('all');
    const more = l('#conversion-completed .cv-more').first();
    await more.scrollIntoViewIfNeeded();
    await more.click();
    const start = await more.boundingBox();
    await onScreen(more);
    await geometry(page, 'file actions');
    await more.focus();
    await refresh();
    await expect(more).toHaveAttribute('aria-expanded', 'true');
    await page.keyboard.press('Escape');
    await expect(more).toHaveAttribute('aria-expanded', 'false');
    await expect(more).toBeFocused();
    assert(Math.abs((await more.boundingBox()).x - start.x) < 1.5);
    await click('#conversion-clear-history');
    await expect(l('.cv-confirm button').first()).toBeFocused();
    await escape();
    await view('queue');
    const summary = l('#conversion-active summary');
    await summary.click();
    await summary.focus();
    await summary.evaluate((e) => {
      window.originalSummary = e;
    });
    data.jobs[0].progress = 74;
    await refresh();
    await expect(l('#conversion-active .cv-percent')).toHaveText('74 %');
    assert(await summary.evaluate((el) => window.originalSummary === el && el.parentElement.open));
    await expect(summary).toBeFocused();
    await geometry(page, 'queue');
    Object.assign(data.jobs[0], {
      status:'verifying', fileCount:5, fileNumber:1, releaseTag:'MDTECH', stage:'merge',
      progress:18.75, stageBytes:12*G, stageTotal:30*G, updated:9998, lastActivity:9997, fps:38.4, etaSeconds:60,
      film:{displayTitle:'Night Sky',releaseYear:2007}, name:'Night.Sky.PENTALOGY.2160p.REMUX-SOURCE',
      outputFile:'Night.Sky.2007.NORDiC.2160p.TrueHD.Atmos.7.1.H265.30Mbps-MDTECH.mkv',
      outputFolder:'/converted/Night.Sky.PENTALOGY.2160p-MDTECH',
      filmOrder:['Night Sky','Moonrise','Planets','Stars','Galaxy'].map(displayTitle => ({displayTitle})),
    });
    const active = l('#conversion-active');
    const note = active.locator('.cv-stale');
    await refresh();
    await expect(active.locator('.cv-phase strong')).toHaveText('40 %');
    await expect(active.locator('.cv-phase span')).toHaveText(language === 'da' ? 'Samler video og lyd' : 'Combining video and audio');
    await expect(active.locator('.cv-speed')).not.toContainText('fps');
    await expect(active.locator('.cv-speed')).not.toContainText('min');
    await expect(active.locator('.cv-meta')).toContainText('MDTECH');
    await expect(active.locator('details')).toContainText('-MDTECH.mkv');
    await expect(active.locator('[aria-current=step]')).toContainText('Night Sky');
    await expect(note).toBeHidden();
    await geometry(page, 'audio progress');
    if (process.env.NFO_SHOTS && engine === 'chromium') {
      await active.evaluate(el => window.scrollBy(0,el.getBoundingClientRect().top - 88));
      await page.screenshot({path:path.join(process.env.NFO_SHOTS, 'status-' + width + '.png')});
    }
    Object.assign(data.jobs[0], {fileNumber:2, stage:'checkSource',stageBytes:24.75*G,stageRate:32*1024**2,
      progress:39.33,film:{displayTitle:'Moonrise',releaseYear:2009},
      outputFile:'Moonrise.2009.NORDiC.2160p.TrueHD.Atmos.7.1.H265.30Mbps-MDTECH.mkv'});
    await refresh();
    await expect(active.locator('.cv-meter')).toContainText(language === 'da' ? '1 af 5 godkendt' : '1 of 5 verified');
    await expect(active.locator('.cv-phase strong')).toHaveText(language === 'da' ? '82,5 %' : '82.5 %');
    await expect(active.locator('.cv-speed')).toContainText('MiB/s');
    await expect(active.locator('.cv-speed')).toContainText(language === 'da' ? 'tilbage af dette trin' : 'left in this step');
    await expect(active.locator('.cv-next')).toContainText(language === 'da' ? 'kopiens lyd' : 'copied audio');
    await expect(active.locator('.cv-updated')).toContainText(language === 'da' ? '2 sek.' : '2 s ago');
    await expect(active.locator('.cv-order-state')).toHaveCount(5);
    await geometry(page,'live progress');
    if (process.env.NFO_SHOTS && engine === 'chromium') {
      await active.evaluate(el => window.scrollBy(0,el.getBoundingClientRect().top - 132));
      await page.screenshot({path:path.join(process.env.NFO_SHOTS, 'live-' + width + '.png')});
    }
    await summary.evaluate(el => { window.originalSummary = el; });
    Object.assign(data.jobs[0], {stage:'checkCopy',stageBytes:15*G,lastActivity:9800});
    await refresh();
    await expect(active.locator('.cv-phase strong')).toHaveText('50 %');
    await expect(active.locator('.cv-speed')).not.toContainText('MiB/s');
    await expect(active.locator('.cv-next')).toContainText('Planets');
    await expect(note).toContainText(language === 'da' ? 'Ingen målbar' : 'No measured');
    assert(await summary.evaluate(el => window.originalSummary === el && el.parentElement.open));
    Object.assign(data.jobs[0], {stage:null,stageTotal:null,updated:9700,lastActivity:null});
    await refresh();
    await expect(note).toContainText(language === 'da' ? 'Serveren svarer' : 'Server responding');
    await expect(active.locator('.cv-phase progress')).toBeHidden();
    data.ready = false;
    await refresh();
    await expect(note).toContainText(language === 'da' ? 'ikke klar' : 'unavailable');
    data.ready = true;
    await refresh();
    if (await summary.evaluate(el => el.parentElement.open)) await summary.click();
    Object.assign(data.jobs[0], {status:'encoding',stage:'video',fileNumber:3,progress:44.6,
      stagePercent:25.9,stageBytes:null,stageTotal:null,stageRate:null,etaSeconds:4150,
      fps:37.5,updated:9998,lastActivity:9998,film:{displayTitle:'Planets',releaseYear:2011}});
    await refresh();
    const films = active.locator('.cv-film-list');
    const current = films.locator('[aria-current=step]');
    await expect(films).toBeVisible();
    await expect(films.locator('li')).toHaveCount(5);
    await expect(films.locator('.cv-verified')).toHaveCount(2);
    await expect(films.locator('li').last()).toContainText(language === 'da' ? 'Afventer' : 'Waiting');
    await expect(current).toContainText('Planets');
    await expect(current.locator('.cv-phase strong')).toHaveText(language === 'da' ? '25,9 %' : '25.9 %');
    await expect(current.locator('.cv-speed')).toContainText('fps');
    await expect(active.locator('.cv-percent')).toHaveText(language === 'da' ? '44,6 %' : '44.6 %');
    assert(await summary.evaluate(el => !el.parentElement.open));
    await geometry(page, 'individual film progress');
    if (process.env.NFO_SHOTS && engine === 'chromium') {
      await active.evaluate(el => window.scrollBy(0,el.getBoundingClientRect().top - 126));
      await page.screenshot({path:path.join(process.env.NFO_SHOTS, 'films-' + width + '.png')});
    }
    await current.evaluate(el => window.activeFilm = el);
    data.jobs[0].stagePercent = 27.1;
    await refresh();
    await expect(current.locator('progress')).toHaveJSProperty('value',27.1);
    assert(await current.evaluate(el => el === window.activeFilm));
    await click('#conversion-active .cv-cancel');
    await geometry(page, 'cancel');
    await escape();
    await view('find');
    await expect(first.locator('input')).toBeChecked();
    const settings = first.locator('button');
    const y = await settings.evaluate((el) => el.offsetTop);
    await first.locator('summary').click();
    await expect(first.locator('.conversion-path')).toBeVisible();
    await geometry(page, 'details');
    assert(
      Math.abs((await settings.evaluate((el) => el.offsetTop)) - y) < 1.5,
      'Opening details moved the settings button',
    );
    await settings.click();
    const dialog = l('#media-conversion-dialog');
    await dialog.locator('.conversion-file').waitFor();
    await geometry(page, 'single');
    await dialog.locator('.conversion-advanced summary').click();
    await expect(dialog.locator('[data-option=audio]')).toHaveCount(0);
    await expect(dialog.locator('.cv-quality')).toContainText('AC-3 2.0 · 256 kbit/s');
    for (const [key, checked] of Object.entries({attachments:true,archive_nfo:true,copy_nfo:false,copy_images:false,external_subtitles:true,chapters:true})) {
      const field = dialog.locator('[data-option=' + key + ']');
      assert.equal(await field.isChecked(),checked,key);
    }
    await dialog.locator('[data-option=copy_images]').scrollIntoViewIfNeeded();
    if (process.env.NFO_SHOTS && process.env.BROWSER !== 'webkit') await page.screenshot({path:path.join(process.env.NFO_SHOTS, 'options-' + width + '.png')});
    await dialog.locator('[data-option=copy_nfo]').check();
    assert(await dialog.locator('[data-option=archive_nfo]').isChecked());
    assert(!(await dialog.locator('[data-option=copy_images]').isChecked()));
    await dialog.locator('[data-option=preset]').selectOption('P4');
    await expect(dialog.locator('.conversion-options p').first()).toContainText('P4');
    await dialog.locator('[data-option=subtitles]').selectOption('languages');
    await dialog.locator('[data-option=subtitle_languages]').fill('invalid language');
    await dialog.locator('.conversion-advanced summary').click();
    await dialog.locator('.cv-actions button').first().click();
    await expect(dialog.locator('[data-option=subtitle_languages]')).toBeVisible();
    await expect(dialog.locator('[data-option=subtitle_languages]')).toBeFocused();
    await onScreen(dialog.locator('[data-option=subtitle_languages]'));
    await escape();
    assert.deepEqual(data.writes, []);
    await l('#cv-tab-find').focus();
    for (const [key, name] of [
      ['ArrowRight', 'library'],
      ['End', 'history'],
      ['Home', 'find'],
      ['ArrowLeft', 'history'],
      ['ArrowRight', 'find'],
    ]) {
      await page.keyboard.press(key);
      await aligned(page, name);
      await expect(l('#cv-tab-' + name)).toBeFocused();
    }
    await l('#conversion-advice-rate').selectOption('20');
    await expect(l('#cv-selection')).toBeHidden();
    await expect(first.locator('.cv-estimate')).toContainText('20 Mbit/s');
    await first.locator('input').check();
    await l('#conversion-recommendations-pages button').last().click();
    await expect(first.locator('strong').first()).toHaveText('Film 6');
    await first.locator('input').check();
    data.storage.locations.forEach((row) => {
      row.writable = false;
    });
    await click('#conversion-queue-selected');
    await expect(l('.cv-editor[open] [type=submit]')).toBeDisabled();
    await expect(l('.cv-editor[open] .cv-notice')).toBeVisible();
    await escape();
    data.storage.locations[0].writable = true;
    data.storage.defaultLocation = 'missing';
    data.failHash = data.files[5].hash;
    await click('#conversion-queue-selected');
    await expect(l('.cv-editor[open] [type=submit]')).toBeDisabled();
    await l('.cv-editor[open] .cv-fields select').selectOption('movies');
    await expect(l('.cv-editor[open] [type=submit]')).toBeEnabled();
    await l('.cv-editor[open] .cv-review summary').click();
    await expect(l('.cv-editor[open] .cv-review li')).toHaveCount(2);
    await geometry(page, 'review');
    const [library, tag] = await l('.cv-editor[open] .cv-fields :is(input,select)').evaluateAll((fields) =>
      fields.map((el) => el.getBoundingClientRect().toJSON()),
    );
    if (width <= 600) {
      assert(tag.top - library.bottom >= 8, 'Review fields need vertical space on mobile');
      assert(Math.abs(library.width - tag.width) < 1, 'Uneven field widths in review');
    } else {
      assert(Math.abs(tag.bottom - library.bottom) < 1, 'Misaligned review fields');
      assert(tag.left - library.right >= 8, 'Review fields need horizontal space');
    }
    assert.deepEqual(data.writes, []);
    await click('.cv-editor[open] [type=submit]');
    await expect(l('.cv-editor[open] .cv-review li')).toHaveCount(1);
    await expect(l('.cv-editor[open] [type=submit]')).toBeEnabled();
    await click('.cv-editor[open] [type=submit]');
    await aligned(page, 'queue');
    assert.deepEqual(
      data.writes.map((w) => [w.key, w.body.torrent_hash, w.body.bitrate, w.body.location]),
      [0, 5, 5].map((i) => ['conversions', data.files[i].hash, 20, 'movies']),
    );
    await page.emulateMedia({ reducedMotion: 'reduce' });
    await view('history');
    for (const theme of themes) {
      await page.evaluate((t) => MediaAppTheme.apply(t), theme);
      await geometry(page, theme);
      await aligned(page, 'history');
    }
    for (const minimal of [false, true]) {
      if (minimal) {
        await page.emulateMedia({ reducedMotion: 'no-preference' });
        await page.evaluate(() => {
          document.documentElement.dataset.reducedMotion = 'true';
        });
      }
      await view(minimal ? 'find' : 'queue');
      assert(
        await l('.conversion-navigation .t-tabs-pill').evaluate((node) =>
          getComputedStyle(node)
            .transitionDuration.split(',')
            .every((t) => parseFloat(t) === 0),
        ),
      );
    }
    assert.deepEqual(await page.evaluate(() => window.violations), []);
    if (width === 390 && nav === 'topbar') {
      const writeCount = data.writes.length;
      await view('history');
      await page.setViewportSize({ width: 844, height: 390 });
      await aligned(page, 'history');
      await geometry(page, 'landscape');
      await page.setViewportSize({ width: 390, height: 844 });
      await aligned(page, 'history');
      await page.waitForLoadState('networkidle', { timeout: 60000 });
      data.role = 'viewer';
      data.jobs = [];
      data.empty = true;
      data.ready = false;
      await page.reload({ waitUntil: 'domcontentloaded' });
      await openView(page, 'conversions');
      await expect(l('#conversion-recommendations .cv-empty')).toBeVisible();
      await expect(l('#conversion-analyze')).toBeHidden();
      await expect(l('#conversion-work-count')).toBeHidden();
      await expect(l('#conversion-page-state')).toHaveAttribute('data-ready', 'false');
      await view('library');
      await l('#cl-rows article').first().waitFor();
      await expect(l('#cl-scan')).toBeHidden();
      await expect(l('#cl-rows :is(button,input)')).toHaveCount(0);
      await expect(l('#cl-selection')).toBeHidden();
      await view('history');
      await expect(l('#conversion-clear-history')).toBeHidden();
      assert.equal(writeCount, data.writes.length);
      assert.deepEqual(await page.evaluate(() => window.violations), []);
    }
    assert.deepEqual(data.errors, []);
    console.log(engine, language, width, nav, 'passed');
  } catch (error) {
    console.error(engine, language, width, nav, 'failed');
    throw error;
  } finally {
    await page.close();
  }
}
(async () => {
  const options = {};
  if (engine === 'chromium' && process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH)
    options.executablePath = process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH;
  const browser = await { chromium, webkit }[engine].launch(options);
  try {
    for (const width of (process.env.WIDTHS || '390 1440 320 768').split(' ').map(Number)) {
      const nav = process.env.NAVIGATION || 'topbar';
      await scenario(browser, width, nav);
    }
  } finally {
    await browser.close();
  }
})().catch((err) => {
  console.error(err);
  process.exitCode = 1;
});
