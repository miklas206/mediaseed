const {openView} = require('./workspace-actions.cjs');
// Real app, intercepted requests only. No external servers, trackers or torrent clients.
const {chromium,webkit} = require(process.env.PLAYWRIGHT_MODULE || '@playwright/test');
const assert = require('node:assert/strict');
const fs = require('node:fs'), path = require('node:path');
const root = path.resolve(__dirname,'../mediaseed/static');
const origin = 'https://mediaseed.test';
const name = 'Sintel (2010) · 1080p WEB-DL';
(async () => {
  const engine = process.env.BROWSER || 'chromium';
  const browser = engine === 'webkit' ? await webkit.launch({headless:true}) : await chromium.launch({executablePath:process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH,args:['--no-sandbox']});
  try {
    for (const width of (process.env.WIDTHS || '390 1440 320 768').split(' ').map(Number)) {
      const language = process.env.LANGUAGE || 'da';
      const page = await browser.newPage({viewport:{width,height:width < 760 ? 844 : 960},isMobile:width < 760,hasTouch:true});
      const errors = [], sent = [], measured = [];
      const now = Date.now()/1000;
      const accounts = [{id:'a',name:'NordicBytes',status:'ok',checkedAt:now,provider:'nordicbytes',globalEvents:[],stats:{uploaded:200*2**30,downloaded:100*2**30,ratio:2}},
        {id:'b',name:'FjordFilm',provider:'unit3d',status:'ok',checkedAt:now,globalEvents:[],stats:{uploaded:50*2**30,downloaded:20*2**30}}];
      let fail = true, releaseTracker, releaseRefresh, scenario, trackerReads = 0;
      const tracker = new Promise(done => {releaseTracker = done;});
      const refresh = new Promise(done => {releaseRefresh = done;});
      const episodes = Array.from({length:34},(_,i) => ({path:'Episode '+i+'.mkv',size:2**24}));
      page.setDefaultTimeout(7500);
      page.on('pageerror',e=>errors.push(String(e)));
      await page.addInitScript(()=>{window.EventSource=class extends EventTarget{close(){}};});
      await page.route('**/*',async r => {
        const req=r.request(),url=new URL(req.url()),p=url.pathname;
        if (url.origin !== origin) {errors.push('Unexpected request outside the app'); return r.abort();}
        if (!p.startsWith('/api/')) {
          const file=path.resolve(root,p==='/'?'index.html':p.replace(/^\/static\//,''));
          if (!file.startsWith(root+'/')||!fs.statSync(file,{throwIfNoEntry:false})?.isFile()) return r.fulfill({status:404});
          return r.fulfill({path:file});
        }
        let data=[];
        if (p==='/api/auth/status') data={needsSetup:false};
        if (p==='/api/auth/me') data={username:'test',role:'administrator',language,csrf:'test',viewScope:'synthetic'};
        if (p==='/api/dashboard') data={runtime:{ready:true,downloadsEnabled:false},torrents:[],queue:{}};
        if (p==='/api/storage') data={locations:[]};
        if (p==='/api/activity') data={entries:[]};
        if (p==='/api/trackers'||p==='/api/search-accounts') data=accounts;
        if (p==='/api/search/plugins') data={plugins:[{name:'public1',fullName:'Open Movies',enabled:true}]};
        if (p==='/api/search') {
          sent.push(req.postDataJSON().query);
          scenario = req.postDataJSON().query === 'Episodes' ? 'stream' : null;
          data={token:'c'.repeat(32)};
        }
        if (p.endsWith('/preview')) {
          data={index:Number(url.searchParams.get('index')),key:url.searchParams.get('key'),fullName:'Sintel.2010.2160p.Complete.Title-MDTECH'};
        }
        if (p.endsWith('/measure')) {
          const {indexes}=req.postDataJSON();
          const defer = !measured.includes(2) && indexes.includes(2);
          if (indexes.includes(2) && measured.filter(i=>i===2).length === 1) assert.deepEqual(indexes,[2]);
          measured.push(...indexes);
          data={observations:indexes.map(index=>({key:'d'.repeat(64),index,status:'seeder',seeds:1,percent:100,durationMs:122,checkedAt:now,
            files:scenario ? episodes : [{path:'Sintel.mkv',size:2**33}],fileCount:scenario ? episodes.length : 1}))};
          if (defer) Object.assign(data.observations.find(row=>row.index===2),{status:'unknown',reason:'deferred',files:[],fileCount:0});
        }
        if (p==='/api/search/'+'c'.repeat(32)) {
          const start=Number(url.searchParams.get('offset'));
          const entries=Array.from({length:53},(_,index)=>({index,key:'d'.repeat(64),canMeasure:true,
            name:index===0?name:index===1?'Sintel.2010..':'Sintel · Archive · '+index,source:'Open Movies',seeders:index===0?94:54-index,leechers:2,size:2**33-index}));
          if (scenario === 'pending') {
            await refresh;
            entries[41].seeders=302;
            entries[42].seeders=301;
            scenario='complete';
          }
          const sort=url.searchParams.get('sort'),sign=url.searchParams.get('direction')==='asc'?1:-1;
          entries.sort((a,b)=>(a[sort]-b[sort])*sign);
          data={results:entries.slice(start,start+50),total:53,unfiltered:53,automatic:true,status:scenario === 'stream' ? 'Running' : 'Stopped'};
          if (scenario === 'stream') scenario = 'pending';
        }
        if (p.startsWith('/api/trackers/') && p.endsWith('/search')) {
          const account=p.split('/')[3], keyword=url.searchParams.get('query');
          sent.push(account+'@'+keyword);
          if (keyword==='Episodes' && account==='b') await tracker;
          if (account==='b'&&fail) return r.fulfill({status:503,json:{detail:'Tracker unavailable or invalid response'}});
          if (keyword==='slow') await new Promise(resolve=>setTimeout(resolve,300));
          const results=account==='a'?
            [{id:'12',name:'Sintel (2010) · 2160p BluRay',size:9040906813,seeders:128,leechers:4,freeleech:100,double_upload:true,featured:true},
              {id:'13',name:'Sintel (2010) · 720p',size:4096,seeders:0,leechers:1,freeleech:0}]
            :[{id:'12',name,size:2**33,seeders:76,leechers:2,freeleech:50,internal:true,refundable:true},
              {id:'14',name:'Sintel · '+keyword+' · <img src=bad> '+ 'long'.repeat(40),size:9100,seeders:66,leechers:1,freeleech:null}];
          if (keyword==='Episodes' && account==='a') results[0].seeders=38;
          data={results:results.filter(x=>!url.searchParams.has('free')||x.freeleech===Number(url.searchParams.get('free'))),checkedAt:now};
        }
        if (p.endsWith('/files') && scenario) {
          trackerReads++;
          data={files:episodes,fileCount:episodes.length};
        } else if (p.endsWith('/files')) data={files:[{path:'Sintel/Film.mkv',size:2**33},{path:'Sintel/da.srt',size:13000}],fileCount:2};
        if (p.endsWith('/prepare') || p.endsWith('/add')) errors.push('Unexpected add action');
        await r.fulfill({json:data});
      });
      const locator = s=>page.locator(s);
      async function screenshot(id) {
        if (process.env.TEST_PICTURES && [390,1440,320].includes(width)) {
          await page.screenshot({animations:'disabled',path:path.join(process.env.TEST_PICTURES,engine+'-'+language+'-'+id+'-'+width+'.png')});
        }
      }
      await page.goto(origin+'/');
      await openView(page, 'torrent-search');
      assert.equal(await locator('#torrent-search form').count(),1);
      assert.ok(await locator('#public-search-form input[value=all]').isChecked());
      const query=locator('input[name=query]'), submit=locator('#public-search-form button');
      await query.fill('Sintel');
      await submit.click();
      await locator('#source-progress.has-errors').waitFor();
      await locator('.tracker-search-result').first().waitFor();
      await locator('.public-search-result').first().waitFor();
      assert.equal(await locator('.search-hit').count(),50);
      await locator('#source-progress summary').click();
      fail=false;
      await locator('#search-source-list button').click();
      await locator('.result-compare').first().waitFor();
      assert.equal(sent.filter(s=>s==='a@Sintel').length,1);
      assert.equal(sent.filter(s=>s==='b@Sintel').length,2);
      assert.equal(sent.filter(s=>s==='Sintel').length,1);
      await locator('#source-progress summary').click();
      await locator('.search-measurement[data-observation="seeder"]').first().waitFor();
      const names=await locator('.search-hit').evaluateAll(nodes=>nodes.slice(0,4).map(n=>n.dataset.index));
      assert.deepEqual(names,['a:12','0','b:12','b:14']);
      assert.equal(await locator('.search-hit img').count(),0);
      assert.ok(measured.length && measured.every(Number.isInteger));
      assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),'Document overflow');
      await locator('.search-hit[data-index="2"] .search-measurement[data-observation="seeder"]').waitFor();
      assert.equal(measured.filter(i=>i===2).length,2);
      await screenshot('search');
      const clipped = locator('.search-hit[data-index="1"]');
      await clipped.locator('.result-name-toggle').click();
      await clipped.locator('h2').filter({hasText:'Complete.Title-MDTECH'}).waitFor();
      await clipped.locator('.result-name-toggle').click();
      assert.equal(await clipped.locator('h2').textContent(),'Sintel.2010..');
      const long = locator('.search-hit[data-index="b:14"]');
      await long.locator('.result-name-toggle').click();
      assert.equal(await long.locator('h2').evaluate(n=>n.scrollHeight<=n.clientHeight+1),true);
      assert.equal(await long.locator('img').count(),0);
      await long.locator('.result-name-toggle').click();
      // A late tracker and a later public poll both insert higher-ranked
      // results. Scroll with real taps and keep keyboard focus inside the list.
      const settle = () => page.evaluate(() => new Promise(resolve =>
        requestAnimationFrame(() => requestAnimationFrame(resolve))));
      async function openFiles(index) {
        const card = locator('.search-hit[data-index="'+index+'"]');
        const head = card.locator('summary'), list = card.locator('.result-file-list');
        await head.evaluate(el => el.scrollIntoView({block:'center',behavior:'instant'}));
        await settle();
        const rect = await head.boundingBox();
        await page.touchscreen.tap(rect.x+rect.width/2,rect.y+rect.height/2);
        await list.locator('li').nth(32).waitFor();
        await list.evaluate(el => {
          el.focus({preventScroll:true});
          el.scrollIntoView({block:'center',behavior:'instant'});
          el.scrollTop=370;
        });
        await settle();
        const measure = () => list.evaluate(el => ({
          y:el.getBoundingClientRect().top, files:el.scrollTop, focus:document.activeElement===el,
        }));
        const a = await measure();
        assert.ok(a.files>=369 && a.focus);
        return async () => {
          await settle();
          const b = await measure();
          assert.ok(Math.abs(a.y-b.y)<=1 && b.files===a.files && b.focus,
            'Preview jumped '+JSON.stringify({index,a,b}));
        };
      }
      await locator('.result-compare').first().click();
      assert.equal(await locator('#search-sheet .source-choice').count(),2);
      assert.match(await locator('.result-cost strong').textContent(),/4 GiB/);
      assert.equal(await locator('#search-sheet [data-search-add]').count(),2);
      await screenshot('compare');
      await locator('.search-close').click();
      await locator('#native-search-next').click();
      await page.waitForFunction(()=>document.querySelectorAll('.search-hit').length===6);
      assert.equal(await locator('.search-hit').first().getAttribute('data-index'),'47');
      await locator('#native-search-previous').click();
      await locator('.tracker-search-result summary').first().click();
      await locator('.result-file-list').first().waitFor();
      await locator('#search-free').click();
      await page.waitForFunction(()=>document.querySelectorAll('.search-hit').length===1);
      assert.equal(await locator('.search-hit').first().getAttribute('data-index'),'a:12');
      await locator('#search-free').click();
      await locator('.result-compare').first().waitFor();
      await query.fill('Episodes');await submit.click();
      await locator('.tracker-search-result[data-index="a:12"]').waitFor();
      await locator('.search-hit[data-index="12"] [data-observation="seeder"]').waitFor();
      const checkPublic = await openFiles('12');
      const before = await page.evaluate(()=>({y:scrollY,q:document.querySelector('.query-field input').value}));
      const submissions = sent.length;
      // A real tap does not scroll a sticky header into the middle of the viewport.
      const navigate = async id => {
        const tab=locator('[data-view="'+id+'"]');
        const touch=async control=>{
          const rect=await control.boundingBox();
          await page.touchscreen.tap(rect.x+rect.width/2,rect.y+rect.height/2);
          await settle();
        };
        if(!await tab.isVisible()) await touch(locator('.app-navigation-toggle'));
        await touch(tab);
        await locator('#'+id).waitFor();
      };
      await navigate('downloads');
      await navigate('torrent-search');
      await settle();
      const after = await page.evaluate(()=>({y:scrollY,q:document.querySelector('.query-field input').value}));
      assert.equal(after.q,before.q);
      assert(Math.abs(after.y-before.y)<2, JSON.stringify({before,after}));
      assert.equal(sent.length,submissions);
      const restored = locator('.search-hit[data-index="12"] .result-file-list');
      await restored.waitFor();
      assert((await restored.evaluate(el=>el.scrollTop))>=369);
      await restored.evaluate(el=>el.focus({preventScroll:true}));
      releaseTracker();
      await locator('.search-hit[data-index="b:12"]').waitFor();
      await checkPublic();
      const checkTracker = await openFiles('a:12');
      releaseRefresh();
      await locator('.search-hit[data-index="42"] .stat-upload b').filter({hasText:'301'}).waitFor();
      await checkTracker();
      assert.equal(trackerReads,1);
      assert.equal(await locator('.result-file-list').count(),2);
      assert.equal(await locator('.search-hit[data-index="12"] .result-file-list').evaluate(el=>el.scrollTop),370);
      await query.fill('Sintel');await submit.click();
      await locator('.result-compare').first().waitFor();
      assert.equal(await locator('.result-file-preview[open]').count(),0);
      await locator('#native-filter-toggle').click();
      await screenshot('filters');
      await locator('#native-search-min').fill('0');
      await locator('#native-search-sort').selectOption('size');
      await locator('#native-search-direction').selectOption('asc');
      await locator('#apply-search-filters').click();
      await page.waitForFunction(()=>document.querySelector('.search-hit')?.dataset.index==='a:13');
      await locator('.search-scope label').nth(1).click();
      const publicCount=sent.filter(s=>!s.includes('@')).length;
      await query.fill('slow');await submit.click();
      await page.waitForFunction(()=>document.querySelector('#source-progress summary')?.textContent.length>0);
      await query.fill('recent');await submit.click();
      await locator('.tracker-search-result').first().waitFor();
      await page.waitForTimeout(420);
      assert.match(await locator('#public-search-results').textContent(),/recent/);
      assert.doesNotMatch(await locator('#public-search-results').textContent(),/slow/);
      await locator('.search-scope label').last().click();
      assert.equal(sent.filter(s=>!s.includes('@')).length,publicCount);
      assert(!await page.evaluate(()=>JSON.stringify(localStorage).includes('recent')));
      assert.deepEqual(errors,[]);
      console.log('PASS',engine,width,language,'combined filters paging retry privacy compare scroll');
      await page.close();
    }
  } finally {await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
