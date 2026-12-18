// Start a static server in mediaseed/ and set MEDIASEED_TEST_ORIGIN. All data is local.
const {chromium, webkit} = require(process.env.PLAYWRIGHT_MODULE || '@playwright/test');
const assert = require('node:assert/strict');

const origin = process.env.MEDIASEED_TEST_ORIGIN || 'http://127.0.0.1:15392';
const phone = {width:390, height:844};
const runtime = () => ({provider:'mediavpn', ready:true, downloadsEnabled:true,
  checkedAt:Date.now()/1000, country:'Denmark', publicIp:'192.0.2.1', profiles:[]});
const rows = Array.from({length:6}, (_, i) => ({
  hash:String(i+1).repeat(40), name:'Open.Movie.' + 'LongName.'.repeat(9) + i,
  state:'downloading', progress:.63, size:6e9, dlspeed:1800000, upspeed:17600,
  source_name:'Demo', category:''
}));

async function check(browser, navigation, role) {
  const page = await browser.newPage({viewport:phone, isMobile:true, hasTouch:true});
  page.setDefaultTimeout(7500);
  page.setDefaultNavigationTimeout(30000);
  const errors = [];
  const identity = {username:'test', managed:true, role, language:'da', csrf:'test', appearance:{navigation}};
  page.on('pageerror', e => errors.push(e.message));
  await page.addInitScript(() => {window.EventSource = class extends EventTarget {close(){}};});
  await page.route('**/api/**', route => {
    const path = new URL(route.request().url()).pathname;
    if (path === '/api/auth/preferences' && route.request().method() === 'PUT') {
      identity.themeOverride = route.request().postDataJSON().themeOverride;
      return route.fulfill({json:{themeOverride:identity.themeOverride}});
    }
    const data = {
      '/api/auth/status':{needsSetup:false}, '/api/auth/me':identity,
      '/api/dashboard':{runtime:runtime(), queue:{active:1,limit:8,waiting:0}, torrents:rows},
      '/api/vpn':runtime(), '/api/client':{name:'qBittorrent',version:'synthetic'},
      '/api/storage':{locations:[{id:'local',label:'Downloads',writable:true,available:true,
        freeBytes:1e12,totalBytes:2e12}],defaultLocation:'local'},
      '/api/storage/folders':{writable:true,folders:[]},
      '/api/activity':{entries:[]}, '/api/insights':{accounts:[],alerts:[],settings:{lowBufferGiB:50}}
    };
    return route.fulfill({json:data[path] || []});
  });
  const locate = selector => page.locator(selector);
  const more = locate('.app-navigation-toggle');
  const panel = locate('#app-more-panel');
  async function tapView(name) {
    await more.tap();
    await panel.locator('[data-view=' + name + ']').tap();
    assert.ok(await panel.isHidden());
  }
  const filters = locate('#show-torrent-filters');
  const visibleTabs = () => locate('#app-navigation [data-view]:visible').evaluateAll(nodes => nodes.map(n => n.dataset.view));
  await page.goto(origin + '/static/index.html');
  await locate('#torrents .torrent').first().waitFor();
  const first = await locate('#torrents .torrent').first().boundingBox();
  assert.ok(first.y < 575 && first.y + first.height <= phone.height, 'First download above the fold');
  const gaps = await page.evaluate(() => {
    const rect = selector => document.querySelector(selector).getBoundingClientRect();
    const flow = rect('#download-flow');
    const nav = rect('#app-navigation');
    const search = rect('#search'), filter = rect('#show-torrent-filters');
    return [rect('.flow-details').top - flow.top, flow.bottom - rect('button.seed-flow-metric').bottom,
      rect('.app-navigation-toggle').left - rect('.topbar > .brand').right,
      filter.left - search.right, flow.top - nav.bottom];
  });
  assert.ok(gaps.every(px => px >= 7.9), 'Space around controls ' + JSON.stringify(gaps));
  assert.ok(await locate('.seed-overview-details #queue-evidence').count());
  assert.equal(await locate('#new-torrent').isVisible(), role !== 'viewer');
  assert.deepEqual(await visibleTabs(), []);
  assert.equal(await locate('html').getAttribute('data-app-navigation'), 'topbar');
  assert.ok((await locate('.topbar').boundingBox()).height <= 64);
  assert.match(await more.getAttribute('aria-label'), /Downloads/);
  await more.tap();
  await panel.waitFor();
  assert.deepEqual(await visibleTabs(), role === 'viewer' ?
    ['downloads','insights','conversions','uploader','vpn'] :
    ['downloads','torrent-search','feeds','trackers','insights','conversions','uploader','vpn']);
  const rect = await panel.boundingBox();
  assert.ok(rect.x >= 0 && rect.x + rect.width <= phone.width + 1 && rect.y >= 0 && rect.y + rect.height < phone.height);
  const tab = locate('#app-more-panel [data-view=insights]');
  await tab.focus();
  await page.evaluate(() => refreshAccountPreferences());
  await page.waitForFunction(() => document.documentElement.dataset.navigationOpen === 'true');
  assert.equal(await tab.evaluate(n => n === document.activeElement), true);
  await page.keyboard.press('Escape');
  assert.ok(await panel.isHidden());
  assert.equal(await more.evaluate(n => n === document.activeElement), true);
  await more.tap();
  await locate('.app-settings-button').tap();
  await locate('.app-settings-close').tap();
  assert.ok(await panel.isHidden());
  await more.tap();
  await tab.tap();
  await locate('#insights').waitFor();
  assert.ok(await panel.isHidden());
  await tapView('downloads');
  if (role === 'administrator') {
    const toolbar = locate('#torrent-move-toolbar');
    const choose = toolbar.getByRole('button',{name:'Vælg viste',exact:true});
    await page.setViewportSize({width:320,height:740});
    await toolbar.locator('.torrent-move-history').evaluate(n=>n.hidden=false);
    const target = await choose.boundingBox();
    assert.ok(target.width >= 44 && target.height >= 44 && target.x + target.width < 320);
    assert.ok((await locate('#search').boundingBox()).width >= 60);
    assert.ok(await toolbar.locator('[data-conversion-history]').isHidden());
    await page.setViewportSize(phone);
    await toolbar.locator('.torrent-move-history').evaluate(n=>n.hidden=true);
    await locate('.app-settings-button').tap();
    await locate('#app-settings .theme-switch select').selectOption('duck-pond');
    const pond = locate('#app-settings .app-settings-panel .pond-motion');
    await pond.waitFor();
    assert.equal(identity.themeOverride,'duck-pond');
    await pond.tap();
    assert.equal(await pond.getAttribute('aria-pressed'),'true');
    assert.equal(await locate('.duck-pond-scene').getAttribute('data-paused'),'true');
    await pond.tap();
    assert.equal(await pond.getAttribute('aria-pressed'),'false');
    await locate('.app-settings-close').tap();
    assert.ok(await pond.isHidden(), 'Theme control stays out of the workspace');
    const boxes = locate('#torrents .torrent-move-select input');
    const bar = locate('#torrent-action-panel');
    const actions = bar.locator('.selection-toggle');
    await boxes.nth(2).evaluate(n => n.scrollIntoView({block:'center', behavior:'instant'}));
    const top = (await boxes.nth(2).boundingBox()).y;
    await boxes.nth(2).tap();
    assert.ok(Math.abs((await boxes.nth(2).boundingBox()).y - top)<2, 'Selection must not move the list');
    assert.equal(await actions.getAttribute('aria-expanded'), 'false');
    assert.ok((await bar.boundingBox()).height < 78, 'Selection bar stays compact');
    await boxes.nth(3).tap();
    assert.equal(await bar.locator('.selection-count').textContent(),'2 valgte');
    await actions.tap();
    assert.equal(await actions.getAttribute('aria-expanded'), 'true');
    assert.ok(await bar.locator('.torrent-action-tabs').isVisible());
    const testPosition = async () => {
      const room = await bar.evaluate(node=>{
        const bounds = node.getBoundingClientRect();
        const header = document.querySelector('.topbar').getBoundingClientRect();
        return Math.min(bounds.top-header.bottom, innerHeight-bounds.bottom, bounds.left, innerWidth-bounds.right);
      });
      assert.ok(room>=8, navigation + ' selection panel touches navigation, gap ' + room);
    };
    await testPosition();
    await page.setViewportSize({width:844,height:390});
    await page.waitForFunction(()=>innerWidth===844 && document.querySelector('.topbar').offsetHeight<=64);
    assert.ok(await more.isVisible());
    await testPosition();
    await bar.locator('.torrent-action-tabs button').last().focus();
    await page.keyboard.press('Escape');
    assert.equal(await actions.getAttribute('aria-expanded'),'false');
    assert.ok(await actions.evaluate(n=>n===document.activeElement));
    await page.setViewportSize(phone);
    await more.waitFor();
    assert.equal(await locate('.torrent-move-select input:checked').count(),2);
    await bar.getByRole('button',{name:'Luk',exact:true}).tap();
    assert.equal(await locate('.torrent-move-select input:checked').count(),0);
    assert.ok(await bar.isHidden());
    await locate('.app-settings-button').tap();
    await locate('#app-settings .theme-switch select').selectOption('follow-hub');
    await page.waitForFunction(()=>document.documentElement.dataset.themeSource==='mediahub');
    assert.equal(await pond.count(),0);
    await locate('.app-settings-close').tap();
    await page.evaluate(()=>scrollTo({top:0, behavior:'instant'}));
  }
  await filters.tap();
  await locate('#filter').focus();
  await locate('#filter').selectOption('downloading');
  await page.keyboard.press('Escape');
  assert.ok(await locate('#filter').isHidden());
  assert.match(await filters.textContent(), /\(1\)/);
  await locate('#reset-torrent-filters').focus();
  await page.keyboard.press('Enter');
  assert.equal(await locate('#filter').inputValue(), 'all');
  assert.equal(await locate('#search').evaluate(n => n === document.activeElement), true);
  await filters.tap();
  await locate('#filter').focus();
  await tapView('vpn');
  await tapView('downloads');
  await page.waitForFunction(() => document.activeElement.id === 'filter');
  await locate('#search').fill('Open');
  await more.tap();
  await page.setViewportSize({width:1440,height:940});
  await page.waitForFunction(() => !document.getElementById('app-more-panel'));
  assert.equal(await locate('#app-navigation [data-view]').count(), 8);
  assert.equal(await locate('html').getAttribute('data-app-navigation'), navigation);
  assert.equal((await visibleTabs()).length, role === 'viewer' ? 5 : 8);
  assert.equal(await locate('#search').inputValue(), 'Open');
  await page.setViewportSize(phone);
  await more.waitFor();
  assert.ok(await panel.isHidden());
  assert.equal(await locate('#app-navigation [data-view]').count(), 8);
  assert.equal(await locate('#search').inputValue(), 'Open');
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1),true);
  if (role === 'administrator' && navigation === 'topbar') {
    // Managed themes use different icon and type widths. Keep account actions
    // and the eight desktop tabs on their respective rows.
    for (const width of [320,1040,1440,1600]) {
      await page.setViewportSize({width,height:900});
      for (const theme of ['classic','soft-orbit','precision-terminal','floating-layers','duck-pond']) {
        const layout = await page.evaluate(theme => {
          MediaAppTheme.applyIdentity({...MediaAppIdentity, themeOverride:theme});
          const rect = selector => document.querySelector(selector).getBoundingClientRect();
          const tabs = [...document.querySelectorAll('#app-navigation button')].filter(n => n.offsetWidth);
          return {
            look:document.documentElement.dataset.look,
            account:rect('#logout').top < rect('.app-settings-button').bottom,
            rows:new Set(tabs.map(n => Math.round(n.getBoundingClientRect().y+n.offsetHeight/2))).size,
            fits:document.documentElement.scrollWidth <= innerWidth+1
          };
        },theme);
        assert.deepEqual(layout,{look:theme,account:true,rows:1,fits:true},theme+' at '+width);
      }
    }
  }
  assert.deepEqual(errors, []);
  console.log(navigation, role, 'Touch, keyboard, refresh, reflow and permissions verified.');
  await page.close();
}

(async () => {
  const browser = process.env.BROWSER === 'webkit' ? await webkit.launch() :
    await chromium.launch({executablePath:process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH || '/usr/bin/chromium', args:['--no-sandbox']});
  try {
    for (const navigation of ['dock-top','dock-bottom','topbar']) await check(browser, navigation, 'administrator');
    await check(browser, 'dock-top', 'viewer');
  } finally { await browser.close(); }
})().catch(error => {console.error(error);process.exitCode = 1;});
