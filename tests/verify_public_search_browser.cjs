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
 try{for(const navigation of ['topbar','dock-top','dock-bottom']){for(const width of [320,390,768,1440]){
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
   if(p==='/api/trackers')data=[{id:'synthetic',name:'Synthetic tracker'}];
   if(p==='/api/activity')data={entries:[]};
   if(p==='/api/search/plugins')data={plugins:[{name:'piratebay',fullName:'The Pirate Bay',enabled:true}]};
   if(p==='/api/search')data={token:'b'.repeat(32)};
   if(p==='/api/search/'+'b'.repeat(32))data={results:[{index:0,name:'Sintel · open movie',source:'example.org',size:1000,seeders:3}],status:'Stopped',total:1};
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
  await page.locator('#reset-torrent-filters').click();
  assert.equal(await page.locator('#torrents .torrent').count(),1);
  const overflow=await page.evaluate(()=>({width:innerWidth,scroll:document.documentElement.scrollWidth,off:[...document.querySelectorAll('body *')].filter(x=>x.getBoundingClientRect().width&&x.getBoundingClientRect().right>innerWidth+2).map(x=>x.tagName+'.'+x.className).slice(0,20)}));
  assert.ok(overflow.scroll<=width+2,JSON.stringify(overflow));
  await page.evaluate(()=>scrollTo(0,0));
  if(width<=760){
   if(navigation!=='dock-bottom'){const gap=await page.evaluate(()=>document.querySelector('.seed-page-heading').getBoundingClientRect().top-document.querySelector('#app-navigation').getBoundingClientRect().bottom);assert.ok(gap>=0,'Navigation overlaps heading: '+gap);}
   const rects=await page.locator('#app-navigation button').evaluateAll(nodes=>nodes.filter(n=>!n.hidden).map(n=>{const r=n.getBoundingClientRect();return {left:r.left,right:r.right,top:r.top,bottom:r.bottom};}));
   for(let i=0;i<rects.length;i++)for(let j=i+1;j<rects.length;j++)assert.ok(rects[i].right<=rects[j].left+1||rects[j].right<=rects[i].left+1||rects[i].bottom<=rects[j].top+1||rects[j].bottom<=rects[i].top+1,'Overlapping navigation');
  }
  if(width===390&&navigation==='dock-top')await page.screenshot({path:'/tmp/mediaseed-mobile-downloads.png',fullPage:true});
  await page.locator('[data-view="torrent-search"]').click();
  assert.ok(await page.locator('#torrent-search #tracker-search').isVisible());
  await page.locator('#public-search-form input').fill('Sintel');
  await page.locator('#public-search-form button').click();
  await page.waitForSelector('.public-search-result');
  assert.match(await page.locator('#public-search-status').textContent(),/Søgning afsluttet/);
  assert.ok(await page.locator('#native-search-plugins').textContent().then(x=>x.includes('The Pirate Bay')));
  if(width===390&&navigation==='dock-top')await page.screenshot({path:'/tmp/mediaseed-mobile-search.png',fullPage:true});
  await page.locator('.public-search-result [data-search-add]').click();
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
