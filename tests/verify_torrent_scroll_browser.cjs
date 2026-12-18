// Load the real UI with synthetic queue samples. Nothing leaves the test origin.
const {chromium, webkit} = require(process.env.PLAYWRIGHT_MODULE || '@playwright/test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const origin = 'https://mediaseed.test';
const root = path.resolve(__dirname, '../mediaseed/static');

async function check(browser, engine, width, height) {
  const mobile = width < 1000;
  const page = await browser.newPage({viewport:{width,height},isMobile:mobile,hasTouch:mobile});
  page.setDefaultTimeout(7500);
  page.setDefaultNavigationTimeout(45000);
  const errors = [];
  const rows = Array.from({length:25}, (_,i) => ({
    hash:(i+1).toString(16).padStart(40, '0'), name:'Synthetic recording ' + (100+i),
    state:'downloading', progress:.52, eta:480, dlspeed:2200000-i*50000,
    upspeed:10000, size:2**31, num_seeds:8, num_leechs:3, tracker_name:'Synthetic'
  }));
  let samples=0, release;
  const pending = new Promise(resolve => {release=resolve;});
  page.on('pageerror', e => errors.push(e.message));
  await page.addInitScript(() => {
    window.EventSource = class extends EventTarget {close(){}};
    localStorage.setItem('mediaseed.torrent-list.v1', JSON.stringify({sort:'dlspeed',direction:'desc'}));
  });
  await page.route('**/*',async r=>{
    const req=r.request(),url=new URL(req.url()),p=url.pathname;
    if (url.origin !== origin || req.method() !== 'GET') {
      errors.push(req.method()+' '+url.pathname);
      return r.abort();
    }
    if (!p.startsWith('/api/')) {
      const file=path.resolve(root,p==='/'?'index.html':p.replace(/^\/static\//,''));
      if (file.startsWith(root+path.sep) && fs.existsSync(file)) return r.fulfill({path:file});
      return r.fulfill({status:404});
    }
    let data=[];
    if (p==='/api/auth/status') data={needsSetup:false};
    if (p==='/api/auth/me') data={role:'administrator',language:'da',csrf:'test'};
    if (p==='/api/dashboard') data={runtime:{provider:'mediavpn',ready:true,downloadsEnabled:true,checkedAt:Date.now()/1000},
      torrents:rows,queue:{limit:8,active:1,waiting:0}};
    if (p==='/api/torrents') data=rows;
    if (p==='/api/activity') data={entries:[]};
    if (p==='/api/storage') data={locations:[{id:'local',freeBytes:2**40,available:true}]};
    if (p.endsWith('/details')) {
      if (url.searchParams.get('section')==='files') {
        samples++;
        data={files:Array.from({length:36},(_,i)=>({name:'Test item '+i+'.mkv',size:2**26,progress:samples/10}))};
      } else {
        await pending;
        data={downloadFolder:{path:'/media/testing'},properties:{total_uploaded:1e6}};
      }
    }
    await r.fulfill({json:data});
  });
  await page.goto(origin+'/');
  await page.locator('#torrents>.torrent').nth(24).waitFor();
  await page.evaluate(()=>document.fonts.ready);
  const settle=()=>page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));
  async function press(locator) {
    // Use real coordinates. Playwright's automatic scrolling would hide a jump.
    const box=await locator.boundingBox();
    assert.ok(box && box.y > 0 && box.y+box.height < height, 'Visible target at '+width);
    const x=box.x+box.width/2,y=box.y+box.height/2;
    if (mobile) await page.touchscreen.tap(x,y);
    else await page.mouse.click(x,y);
  }
  async function measure(item) {
    return item.evaluate(e=>{
      const content=e.querySelector('.seed-inline-content');
      return {y:e.getBoundingClientRect().top,top:scrollY,files:content.scrollTop,
        height:content.clientHeight,open:e.classList.contains('seed-is-expanded')};
    });
  }
  async function checkSample(item, reorder=false) {
    const before=await measure(item);
    for(const row of rows) row.upspeed+=87000;
    await page.evaluate(data=>applyTorrentSnapshot(data,torrentListRequest),rows);
    await settle();
    const after=await measure(item);
    const where=JSON.stringify({engine,width,before,after});
    assert.ok(after.open && Math.abs(before.y-after.y)<=1,'Open torrent moved '+where);
    if (!reorder) assert.ok(Math.abs(before.top-after.top)<=1,'Page jumped '+where);
    assert.ok(Math.abs(before.files-after.files)<=1 && Math.abs(before.height-after.height)<=1,'File pane changed '+where);
  }
  for(const index of [10,24]){
    const item=page.locator('#torrents [data-hash="'+rows[index].hash+'"]');
    const toggle=item.locator('.seed-expand-toggle');
    await toggle.evaluate(b=>b.scrollIntoView({block:'center',behavior:'instant'}));
    await settle();
    const start=await measure(item);
    await press(toggle);
    await item.locator('.seed-inline-details').waitFor();
    await checkSample(item);
    release();
    await item.locator('.seed-inline-folder').getByText(/\/media\/testing/).waitFor();
    assert.ok(Math.abs((await measure(item)).y-start.y)<=1, 'Opening details moved the row');
    await press(item.locator('.seed-show-files'));
    const content=item.locator('.seed-inline-content');
    await content.getByText('Test item 35.mkv',{exact:true}).waitFor();
    await content.evaluate(e=>{e.scrollIntoView({block:'center',behavior:'instant'});e.scrollTop=433;});
    await settle();
    const before=await measure(item);
    assert.ok(before.files>400 && before.top>height);
    const count=samples;
    await checkSample(item);
    assert.equal(samples,count,'A speed update must reuse the detail cache');
    if(index===10){
      const initial=rows[index].dlspeed;
      rows[index].dlspeed=rows[3].dlspeed+1;
      await checkSample(item,true);
      assert.equal(await item.evaluate(e=>[...e.parentElement.children].indexOf(e)),3);
      rows[index].dlspeed=initial;
      await checkSample(item,true);
    }
    // A genuinely new file sample may change the cells, never the reader's place.
    await page.evaluate(()=>seedDetailCache.clear());
    await checkSample(item);
    await content.getByText((count+1)*10+'%',{exact:true}).first().waitFor();
    assert.equal((await measure(item)).files,before.files);
    await toggle.evaluate(b=>b.scrollIntoView({block:'center',behavior:'instant'}));
    await settle();
    const near=await measure(item);
    await press(toggle);
    await item.locator('.seed-inline-details').waitFor({state:'hidden'});
    await settle();
    const closed=await measure(item);
    const where=JSON.stringify({engine,width,index,near,closed});
    assert.ok(Math.abs(closed.y-near.y)<=1,'Closing moved the trigger '+where);
    if(index===24){
      // A live summary can arrive while reading the last collapsed row.
      await page.evaluate(()=>window.scrollTo({top:document.scrollingElement.scrollHeight,behavior:'instant'}));
      const files=item.locator('.seed-show-files');
      await files.evaluate(button=>{
        button.focus({preventScroll:true});
        button.addEventListener('blur',()=>{button.dataset.lostFocus='yes';},{once:true});
      });
      await settle();
      const last=await measure(item);
      for(const row of rows) row.upspeed+=13000;
      await page.evaluate(data=>applyTorrentSnapshot(data,torrentListRequest),rows);
      await settle();
      const sample=await measure(item);
      assert.ok(Math.abs(sample.top-last.top)<=1 && Math.abs(sample.y-last.y)<=1,
        'Live sample moved the last row '+JSON.stringify({engine,width,last,sample}));
      assert.ok(await files.evaluate(button=>button===document.activeElement && !button.dataset.lostFocus),'File button lost focus');
      await page.evaluate(async ()=>{
        await refresh();
        expireConnection();
        storageRefreshAt=0;
        await refreshAuxiliary();
      });
      await settle();
      const reloaded=await measure(item);
      assert.ok(Math.abs(reloaded.top-last.top)<=1 && Math.abs(reloaded.y-last.y)<=1,
        'Refresh moved the last row '+JSON.stringify({engine,width,last,reloaded}));
    }
  }
  assert.deepEqual(errors,[]);
  console.log(JSON.stringify({engine,width,height,samples,positions:'stable'}));
  await page.close();
}

(async()=>{
  for (const [engine,type] of Object.entries({chromium,webkit})) {
    const browser=await type.launch(engine==='chromium'?{executablePath:process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH || '/usr/bin/chromium',args:['--no-sandbox']}: {});
    try {
      for (const [width,height] of [[390,844],[1440,960],[844,390],[320,640]]) await check(browser,engine,width,height);
    } finally {await browser.close();}
  }
})().catch(err=>{console.error(err);process.exitCode=1;});
