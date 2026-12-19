// Real layout + synthetic queue. Nothing escapes the intercepted application origin.
const {chromium,webkit} = require(process.env.PLAYWRIGHT_MODULE || '@playwright/test');
const {openFilters} = require('./workspace-actions.cjs');
const assert = require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path');
const root=path.resolve(__dirname,'../mediaseed/static');
const origin='https://mediaseed.test';
(async()=>{
  const engine=process.env.BROWSER || 'chromium', language=process.env.LANGUAGE || 'da';
  const browser=engine==='webkit'? await webkit.launch() : await chromium.launch({executablePath:process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH || '/usr/bin/chromium',args:['--no-sandbox']});
  try {
    for(const width of (process.env.WIDTHS || '390 1440 320 768').split(' ').map(Number)){
      const page=await browser.newPage({viewport:{width,height:width<760?844:920},isMobile:width<760,hasTouch:true});
      page.setDefaultTimeout(5800);
      const failures=[],writes=[],row={hash:'a'.repeat(40),state:'stalledDL',name:'Sintel (2010) · 1080p WEB-DL',
        progress:.5,added_on:1734000000,size:2**33,dlspeed:0,upspeed:220000,num_seeds:0,num_leechs:3,tracker_name:'Open Cinema'};
      const cfg={accounts:[{id:'one',name:'NordicBytes'}],trackers:[],onlyFree:true,sharePrivate:false,automatic:true};
      const token='c'.repeat(32);
      const review={token,phase:'ready',choices:[
        {choice:'1'.repeat(32),kind:'local',name:'Sintel · LinuxFilm',gain:2**30},
        {choice:'2'.repeat(32),kind:'peers',name:row.name},
        {choice:'3'.repeat(32),kind:'public',source:'Open Cinema',name:row.name,covered:100,seeders:14,files:[{path:'movie/Sintel.mkv',size:row.size}]},
        {choice:'4'.repeat(32),kind:'tracker',source:'NordicBytes',name:'Sintel · 1080p · ' + 'x'.repeat(105),
        private:true,seeders:53,free:100,double:true,files:[{path:'<img src=bad>'+'a'.repeat(180),size:row.size}]}],size:row.size};
      page.on('pageerror',e=>failures.push(e.message));
      await page.addInitScript(()=>{window.EventSource=class extends EventTarget{close(){}};});
      // A slow last script must not leave the cached first row without its actions.
      let finishLoading;
      const ready = new Promise(resolve => {finishLoading = resolve;});
      let earlyLogin = false;
      await page.route('**/*',async r=>{
        const req=r.request(),url=new URL(req.url()),p=url.pathname;
        if (url.origin !== origin){failures.push('unexpected external request');return r.abort();}
        if(!p.startsWith('/api/')){
          const file=path.resolve(root,p==='/'?'index.html':p.replace(/^\/static\//,''));
          if(!file.startsWith(root+'/')||!fs.statSync(file,{throwIfNoEntry:false})?.isFile()) return r.fulfill({status:404});
          if(p==='/static/recovery.js') await ready;
          return r.fulfill({path:file});
        }
        let data=[];
        if(req.method()!=='GET')writes.push(p);
        if(p==='/api/auth/status'){
          earlyLogin = !await page.evaluate(() => Boolean(window.MediaSeedRecovery));
          data={needsSetup:false};
        }
        if(p==='/api/auth/me')data={role:'administrator',language,csrf:'test',viewScope:'synthetic'};
        if(p==='/api/dashboard')data={runtime:{provider:'mediavpn',ready:true,downloadsEnabled:true,checkedAt:Date.now()/1000,
          country:'Denmark',publicIp:'192.0.2.3',forwardedPort:42123},torrents:[row],queue:{limit:8,active:1,waiting:0}};
        if(p==='/api/storage')data={locations:[{id:'local',freeBytes:2**41,available:true}]};
        if(p==='/api/activity')data={entries:[]};
        if(p==='/api/recovery/settings'){
          if(req.method()==='PUT')Object.assign(cfg,req.postDataJSON());
          data=cfg;
        }
        if(p==='/api/recovery/'+row.hash+'/automatic'){
          assert.equal(req.method(),'PUT');
          data={excluded:!req.postDataJSON().enabled};
          row.recovery=data.excluded?{status:'excluded',excluded:true}:undefined;
        }
        if(p==='/api/recovery/'+row.hash+'/find')data={token,phase:'search'};
        if(p==='/api/recovery/review/'+token)data=review;
        if(p==='/api/recovery/activate'){
          const {choice}=req.postDataJSON();
          if(choice!==review.choices[0].choice)failures.push('wrong source');
          data=row.recovery={active:true,kind:'local',name:'Sintel · LinuxFilm',confirmed:2**28,status:'verified'};
        }
        if(p==='/api/recovery/'+row.hash+'/stop')data=row.recovery={...row.recovery,status:'stopped',active:false};
        return r.fulfill({json:data});
      });
      const loc=selector=>page.locator(selector),tap=async s=>loc(s).tap();
      const shot=async label=>{if(process.env.TEST_PICTURES && [390,1440].includes(width))await page.waitForTimeout(330).then(()=>page.screenshot({path:path.join(process.env.TEST_PICTURES,[engine,language,label,width].join('-')+'.png')}));};
      const assertLayout=async selector=>{
        const bad=await loc(selector).evaluate(node=>[node,...node.querySelectorAll('button,summary,h2,p,label,strong,li,.recovery-content')].filter(n=>{
          const rect=n.getBoundingClientRect();
          return rect.width && (rect.left<0 || rect.right>window.innerWidth+1 || n.scrollWidth > n.clientWidth+2 && n.clientWidth>0);
        }).map(n=>n.className+' '+n.textContent.slice(0,30)));
        assert.deepEqual(bad,[],width+'px '+selector+': '+JSON.stringify(bad));
      };
      await page.goto(origin,{waitUntil:'commit'});
      try {
        await page.waitForFunction(() => typeof initializeLogin === 'function');
        assert.equal(await page.evaluate(() => Boolean(window.MediaSeedRecovery)),false);
      } finally {
        finishLoading();
      }
      await loc('#torrents .torrent').waitFor();
      assert.equal(earlyLogin,false);
      assert.equal(await loc('#torrents [data-recovery]').count(),1);
      await loc('#search').fill('1080p.sintel');
      assert.equal(await loc('#torrents .torrent').count(),1);
      await loc('#search').fill('Sintel.2010');
      assert.equal(await loc('#torrents .torrent').count(),1);
      await loc('#search').fill('');
      if(width<=760){
        await loc('#sort').selectOption('size');
        const prior=await loc('#sort-direction').inputValue();
        await tap('#reverse-downloads');
        assert.notEqual(await loc('#sort-direction').inputValue(),prior);
        await shot('download-tools');
        await tap('#reverse-downloads');
      }
      await openFilters(page);
      await tap('.seed-list-options summary');
      await tap('#recovery-settings');
      await loc('#recovery-sheet input[name=automatic]').waitFor();
      assert(await loc('#recovery-sheet input[name=automatic]').isChecked());
      assert(await loc('#recovery-sheet input[name=sharePrivate]').isDisabled());
      await shot('recovery-settings');
      for (const height of [685, 568, 844]) {
        await page.setViewportSize({width,height});
        const fits = await loc('.recovery-flag').evaluateAll(flags => flags.every(label => {
          const box = label.getBoundingClientRect();
          const last = label.querySelector('span').getBoundingClientRect();
          return last.bottom <= box.bottom - 10 && box.bottom <= label.nextElementSibling.getBoundingClientRect().top - 6;
        }));
        assert(fits, 'Help text overlaps the next setting at ' + width + 'x' + height);
      }
      await page.setViewportSize({width,height:width<760?844:920});
      await assertLayout('#recovery-sheet');
      await tap('#recovery-sheet input[name=site]');
      assert(!await loc('#recovery-sheet input[name=sharePrivate]').isDisabled());
      await tap('#recovery-sheet .primary');
      await loc('#recovery-sheet').waitFor({state:'hidden'});
      assert.deepEqual(cfg.trackers,['one']);
      assert(!cfg.sharePrivate);
      await tap('#torrents .torrent-menu summary');
      const menu = loc('#torrents .torrent-menu[open]');
      await page.waitForFunction(() => document.querySelector('.torrent-menu[open]')?.hasAttribute('data-upward'));
      const panel = menu.locator('.torrent-menu-content');
      const box = await panel.boundingBox();
      assert(box.x >= 11 && box.x + box.width <= width - 11);
      assert(await panel.locator('button').evaluateAll(nodes =>
        nodes.filter(node => node.offsetHeight).every(node => node.offsetHeight >= 44)));
      // Opening the menu can leave the pointer on the last pixel of an action.
      const action = menu.locator('[data-recovery]');
      await action.scrollIntoViewIfNeeded();
      const bounds = await action.boundingBox();
      await page.mouse.move(bounds.x + bounds.width / 2, Math.floor(bounds.y + bounds.height - 0.1));
      const drift = await action.evaluate(async element => {
        const tops = [];
        for (let frame = 0; frame < 8; frame++) {
          await new Promise(requestAnimationFrame);
          tops.push(element.getBoundingClientRect().top);
        }
        return Math.max(...tops) - Math.min(...tops);
      });
      assert(drift < 0.25, 'Menu action moved under the pointer');
      await tap('[data-recovery]');
      for(const skip of [true,false]){
        await assertLayout('#recovery-sheet');
        await tap('.recovery-auto-choice');
        await loc('#recovery-sheet').waitFor({state:'hidden'});
        assert.equal(!!row.recovery?.excluded,skip);
        await tap('#torrents .torrent-menu summary');
        await tap('[data-recovery]');
      }
      await tap('.recovery-find');
      await loc('.recovery-choice').first().waitFor();
      assert.equal(await loc('.recovery-choice').count(),4);
      await shot('recovery');
      await assertLayout('#recovery-sheet');
      await loc('.recovery-choice summary').last().tap();
      assert.equal(await loc('.recovery-choice img').count(),0);
      await assertLayout('#recovery-sheet');
      assert(!writes.includes('/api/recovery/activate'));
      await loc('.recovery-activate').first().tap();
      await loc('.recovery-note').waitFor();
      await tap('#torrents .torrent-menu summary');
      await tap('[data-recovery]');
      await assertLayout('#recovery-sheet');
      await tap('.recovery-stop');
      await loc('#recovery-sheet').waitFor({state:'hidden'});
      assert.equal(row.recovery.active,false);
      // Advance the samples explicitly while testing the rolling 24-point window.
      await page.waitForFunction(() => !refreshing);
      await page.evaluate(()=>{
        refreshing = true;
        const at=Date.now();
        transferHistory=Array.from({length:23},(_,i)=>({at:at-(23-i)*5000,dl_info_speed:(12+Math.sin(i*.7)*4+i*.7+Math.sin(i*.2)*9)*2**20,up_info_speed:(8+Math.cos(i*.5)*3+Math.sin(i*.8)*2)*2**20}));
        transferHistory[9].gap=true;
        lastTorrentSample=at;
        MediaSeedList.renderSummary();
      });
      assert.equal(await loc('.seed-rate-download .rate-spark path').count(),1);
      const assertSolidRate=async selector=>{
        const shapes=await loc(selector).evaluateAll(paths=>paths.map(p=>({
          moves:(p.getAttribute('d').match(/M/g)||[]).length,joins:(p.getAttribute('d').match(/L/g)||[]).length,
          dash:getComputedStyle(p).strokeDasharray
        })));
        assert.deepEqual(shapes,[{moves:1,joins:1,dash:'none'}]);
      };
      await assertSolidRate('.seed-rate-download .rate-spark path');
      await assertSolidRate('.seed-rate-upload .rate-spark path');
      await tap('.seed-rate-download');
      const chart=loc('#rate-sheet svg[role=slider]');
      await chart.waitFor();
      assert.equal(await chart.getAttribute('aria-valuemax'),'23');
      await assertSolidRate('#rate-sheet .history-line');
      assert(await chart.evaluate(svg=>Array.from(svg.querySelectorAll('path,line')).every(p=>getComputedStyle(p).strokeDasharray==='none')));
      assert.equal((await loc('#rate-sheet .history-area').getAttribute('d')).match(/M/g).length,1);
      await chart.press('Home');
      assert.equal(await chart.getAttribute('aria-valuenow'),'0');
      await chart.press('ArrowRight');
      assert.equal(await chart.getAttribute('aria-valuenow'),'1');
      const advance = () => page.evaluate(() => {
        lastTorrentSample = Math.max(lastTorrentSample + 1, Date.now());
        MediaSeedList.renderSummary();
      });
      const selected = await chart.getAttribute('aria-valuetext');
      await advance();
      assert.equal(await chart.getAttribute('aria-valuenow'),'0');
      assert.equal(await chart.getAttribute('aria-valuetext'),selected);
      await advance();
      assert.equal(await chart.getAttribute('aria-valuenow'),'0');
      assert.notEqual(await chart.getAttribute('aria-valuetext'),selected);
      await chart.tap({position:{x:165,y:80}});
      assert(Number(await chart.getAttribute('aria-valuenow'))>1);
      await page.waitForTimeout(500);
      assert(await chart.evaluate(e=>e.viewBox.baseVal.height===e.clientHeight && e.viewBox.baseVal.width===e.clientWidth),'Rate markers must keep their circular shape');
      await shot('rates');
      await assertLayout('#rate-sheet');
      await tap('#rate-sheet header button');
      await tap('.seed-rate-upload');
      await chart.waitFor();
      assert.match(await chart.getAttribute('aria-label'),/Upload/i);
      await assertSolidRate('#rate-sheet .history-line');
      await tap('#rate-sheet header button');
      await page.evaluate(() => {refreshing = false;});
      assert.deepEqual(failures,[]);
      console.log(engine,language,width,'passed');
      await page.close();
    }
  } finally {await browser.close();}
})().catch(err=>{console.error(err);process.exitCode=1;});
