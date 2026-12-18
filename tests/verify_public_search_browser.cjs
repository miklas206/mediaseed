const {openView} = require('./workspace-actions.cjs');
const {chromium,webkit}=require(process.env.PLAYWRIGHT_MODULE || '@playwright/test');
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
(async()=>{
 const root=path.resolve(__dirname,'../mediaseed/static');
 const server=require('node:http').createServer((req,res)=>{
  const file=path.resolve(root,req.url==='/'?'index.html':new URL(req.url,'http://local').pathname.replace(/^\/static\//,''));
  if(!file.startsWith(root+'/')){res.writeHead(404);return res.end();}
  try{res.setHeader('Content-Type',file.endsWith('.js')?'text/javascript':file.endsWith('.css')?'text/css':'text/html');res.end(fs.readFileSync(file));}catch{res.writeHead(404);res.end();}
 });
 await new Promise(r=>server.listen(0,'127.0.0.1',r));
 const browser=process.env.BROWSER==='webkit' ? await webkit.launch({headless:true,env:{...process.env,WEBKIT_DISABLE_SANDBOX_THIS_IS_DANGEROUS:'1'}}) : await chromium.launch({executablePath:process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH,args:['--no-sandbox']});
 try{for(const navigation of ['topbar','dock-top','dock-bottom']){for(const width of [320,390,768,1440,1920]){
  const page=await browser.newPage({viewport:{width,height:900}}),errors=[];
  page.on('pageerror',e=>errors.push(e.message));
  await page.addInitScript(navigation=>{localStorage.setItem('mediaseed.navigation.v1',navigation);window.EventSource=class extends EventTarget{close(){}};},navigation);
  const rows=[{hash:'a'.repeat(40),name:'Sintel.2010.1080p.Open.Movie',state:'uploading',progress:1,size:1000,ratio:2,source_name:'Torrents.csv',dlspeed:0,upspeed:1000,category:''}];
  await page.route('**/api/**',async route=>{
   const url=new URL(route.request().url()),p=url.pathname;let data=[];
   if(p==='/api/auth/status')data={needsSetup:false};
   if(p==='/api/auth/me')data={username:'synthetic',role:'administrator',language:'da',csrf:'synthetic'};
   if(p==='/api/dashboard')data={runtime:{ready:false,downloadsEnabled:false},torrents:rows,queue:{active:0,waiting:0}};
   if(p==='/api/storage')data={defaultLocation:'local',locations:[{id:'local',label:'Local',available:true,writable:true,freeBytes:1e12,totalBytes:1e12}]};
   if(p==='/api/storage/folders')data={folders:[],writable:true};
   if(['/api/trackers','/api/search-accounts'].includes(p))data=[{id:'synthetic',name:'Synthetic tracker'}];
   if(p==='/api/activity')data={entries:[]};
   if(p==='/api/search/plugins')data={plugins:[{name:'piratebay',fullName:'The Pirate Bay',enabled:true}]};
   if(p==='/api/search')data={token:'b'.repeat(32)};
   if(p==='/api/search/'+'b'.repeat(32)){
    const min=Number(url.searchParams.get('minSeeders'));
    const items=[{index:85,key:'b'.repeat(64),canMeasure:true,name:'Sintel · open movie',source:'example.org',size:1000,seeders:3},
      {index:0,key:'a'.repeat(64),canMeasure:true,name:'Sintel · Archive',source:'example.org',size:90000,seeders:0}];
    const visible=items.filter(row=>row.seeders>=min);
    const key=url.searchParams.get('sort');
    visible.sort((a,b)=>(a[key]-b[key])*(url.searchParams.get('direction')==='asc'?1:-1));
    data={results:visible,status:'Stopped',total:visible.length,unfiltered:2,automatic:true};
   }
   if(p==='/api/search/'+'b'.repeat(32)+'/measure'){
    const {indexes}=route.request().postDataJSON();
    data={observations:indexes.map(index=>({index,key:(index===85?'b':'a').repeat(64),status:'seeder',
      seeds:1,percent:100,durationMs:142,checkedAt:Date.now()/1000,
      files:[{path:'Sintel/Film.mkv',size:946},{path:'Sintel/<img src=x>.srt',size:54}],fileCount:2}))};
   }
   if(p==='/api/search/'+'b'.repeat(32)+'/prepare')data={magnet:'magnet:?xt=urn:btih:'+'a'.repeat(40),name:'Sintel'};
   await route.fulfill({json:data});
  });
  await page.goto('http://127.0.0.1:'+server.address().port);
  await page.waitForSelector('#torrents .torrent');
  assert.ok(await page.locator('#torrents').textContent().then(x=>x.includes('Torrents.csv')));
  await page.evaluate(()=>{document.querySelector('#source-filter').selectedIndex=-1;renderTorrents();});
  assert.equal(await page.locator('#source-filter').inputValue(),'all');
  assert.equal(await page.locator('#torrents .torrent').count(),1);
  await page.locator('#search').fill('no match');
  await page.keyboard.press('Tab');
  const reset = page.locator('#reset-torrent-filters');
  await reset.focus();
  const free = await reset.evaluate(button => {
    const row = button.parentElement.getBoundingClientRect();
    const box = button.getBoundingClientRect();
    const style = getComputedStyle(button);
    const ring = parseFloat(style.outlineWidth) + parseFloat(style.outlineOffset);
    return Math.min(box.top - row.top, row.bottom - box.bottom) - ring;
  });
  assert.ok(free >= 3, 'Reset focus touches the toolbar at ' + width);
  await reset.click();
  assert.equal(await page.locator('#torrents .torrent').count(),1);
  const overflow=await page.evaluate(()=>({width:innerWidth,scroll:document.documentElement.scrollWidth,off:[...document.querySelectorAll('body *')].filter(x=>x.getBoundingClientRect().width&&x.getBoundingClientRect().right>innerWidth+2).map(x=>x.tagName+'.'+x.className).slice(0,20)}));
  assert.ok(overflow.scroll<=width+2,JSON.stringify(overflow));
  await page.evaluate(()=>scrollTo(0,0));
  const layout = await page.evaluate(() => {
    const nav = document.querySelector('#app-navigation');
    const header = document.querySelector('.topbar');
    const edge = nav.getBoundingClientRect();
    const actions = [...nav.querySelectorAll('button')].filter(el => el.offsetWidth);
    return {
      clipped: nav.scrollWidth > nav.clientWidth + 1 || actions.some(el => {
        const box = el.getBoundingClientRect();
        return box.left < edge.left - 1 || box.right > edge.right + 1;
      }),
      accountRow: document.querySelector('#logout').getBoundingClientRect().top <
        header.querySelector('.app-settings-button').getBoundingClientRect().bottom,
    };
  });
  assert.ok(layout.accountRow && !layout.clipped, navigation + ' ' + width + ' ' + JSON.stringify(layout));
  if(width<=760){
   const gap=await page.evaluate(()=>document.querySelector('.seed-page-heading').getBoundingClientRect().top-document.querySelector('#app-navigation').getBoundingClientRect().bottom);
   assert.ok(gap>=8,'Navigation touches heading: '+gap);
   const rects=await page.locator('#app-navigation button').evaluateAll(nodes=>nodes.filter(n=>n.offsetWidth).map(n=>{const r=n.getBoundingClientRect();return {left:r.left,right:r.right,top:r.top,bottom:r.bottom};}));
   assert.equal(rects.length,1,'One main menu in the phone header');
   assert.ok((await page.locator('header.topbar').boundingBox()).height <= 64);
   assert.ok(rects.every(rect => rect.top === rects[0].top && rect.bottom - rect.top >= 44));
   for(let i=0;i<rects.length;i++)for(let j=i+1;j<rects.length;j++)assert.ok(rects[i].right<=rects[j].left+1||rects[j].right<=rects[i].left+1||rects[i].bottom<=rects[j].top+1||rects[j].bottom<=rects[i].top+1,'Overlapping navigation');
  }
  if(width===390&&navigation==='dock-top')await page.screenshot({path:'/tmp/mediaseed-mobile-downloads.png',fullPage:true});
  await openView(page, 'torrent-search');
  assert.ok(await page.locator('#public-search-form input[value=all]').isChecked());
  await page.locator('.search-scope label').last().click();
  await page.locator('#public-search-form input[type=search]').fill('Sintel');
  await page.locator('#public-search-form button').click();
  await page.waitForSelector('.public-search-result');
  assert.match(await page.locator('#public-search-status').textContent(),/Søgning afsluttet/);
  assert.ok(await page.locator('#native-search-plugins').textContent().then(x=>x.includes('The Pirate Bay')));
  if(width===390&&navigation==='dock-top'){
   const firstResult=await page.locator('.public-search-result').first().evaluate(n=>n.getBoundingClientRect().top + scrollY);
   assert.ok(firstResult < 600, 'First mobile result is visible above the fold: ' + firstResult);
   await page.screenshot({path:'/tmp/mediaseed-mobile-search.png',fullPage:true});
  }
  await page.waitForSelector('.search-measurement[data-observation="seeder"]');
  assert.equal(await page.locator('#native-search-min').inputValue(),'1');
  assert.equal(await page.locator('.public-search-result').count(),1);
  await page.keyboard.press('Tab');
  const measure = page.locator('.search-commands [data-probe]').first();
  await measure.focus();
  const spacing = await measure.evaluate(button => {
    const next = button.parentElement.querySelector('[data-search-add]').getBoundingClientRect();
    const box = button.getBoundingClientRect();
    const style = getComputedStyle(button);
    const ring = Math.max(0, parseFloat(style.outlineWidth) + parseFloat(style.outlineOffset));
    return {
      visible: button.matches(':focus-visible') && parseFloat(style.outlineWidth) > 0,
      clear: Math.max(next.left - box.right, next.top - box.bottom) - ring,
    };
  });
  assert.ok(spacing.visible && spacing.clear >= 3, 'Search actions at ' + width + ': ' + JSON.stringify(spacing));
  await page.locator('.result-file-preview summary').first().click();
  await page.locator('.result-file-list li').nth(1).waitFor();
  assert.equal(await page.locator('.result-file-list li').count(),2);
  assert.equal(await page.locator('.result-file-list img').count(),0);
  assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+2),'Overflow in file list');
  const summary = page.locator('#native-filter-toggle');
  await summary.click();
  await page.locator('#native-search-auto').uncheck();
  await page.locator('#native-search-min').fill('0');
  await page.locator('#native-search-sort').selectOption('size');
  await page.locator('#apply-search-filters').click();
  await page.locator('[data-search-add="0"]').waitFor();
  await page.waitForFunction(()=>document.querySelector('.public-search-result')?.dataset.index==='0');
  assert.match(await page.locator('#search-order').textContent(),/Filstørrelse/);
  assert.match(await page.locator('#active-search-filters').textContent(),/Min. 0/);
  await summary.click();
  await page.keyboard.press('Escape');
  assert.ok(await summary.evaluate(el => document.activeElement === el));
  await page.locator('#search-order').click();
  await page.locator('#native-search-direction').selectOption('asc');
  await page.locator('#apply-search-filters').click();
  await page.waitForFunction(()=>document.querySelector('.public-search-result')?.dataset.index==='85');
  await page.locator('[data-search-add="85"]').click();
  await page.waitForSelector('#add-torrent[open]');
  assert.match(await page.locator('#add-magnet').inputValue(),/^magnet:/);
  assert.ok(await page.locator('#add-start').isDisabled());
  if(width<=900){
   const small=await page.locator('input:not([type=checkbox]):not([type=radio]):not([type=range]),textarea,select').evaluateAll(nodes=>nodes.filter(n=>n.getBoundingClientRect().width>0&&parseFloat(getComputedStyle(n).fontSize)<16).map(n=>n.id));
   assert.deepEqual(small,[],'Editable controls must not trigger iOS focus zoom');
   assert.ok(!(await page.locator('meta[name=viewport]').getAttribute('content')).includes('user-scalable=no'));
  }
  assert.deepEqual(errors,[]);console.log('PASS',navigation,width);await page.close();
 }}}finally{await browser.close();server.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
