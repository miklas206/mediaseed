const {chromium}=require(process.env.MEDIASEED_PLAYWRIGHT || '@playwright/test');
const fs=require('node:fs'),assert=require('node:assert/strict');
(async()=>{
 const browser=await chromium.launch({executablePath:process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH,args:['--no-sandbox']});
 const source=fs.readFileSync(process.env.MEDIASEED_TEST_SCRIPT || require('node:path').join(require('node:os').tmpdir(),'mediaseed-userscript-test.js'),'utf8');
 for(const width of [320,390,768]){
  const context=await browser.newContext({viewport:{width,height:844},hasTouch:true}),store=new Map(),opened=[],requests=[],errors=[];
  await context.exposeBinding('gmGet',(_,k)=>store.get(k));await context.exposeBinding('gmSet',(_,k,v)=>{store.set(k,v);});
  await context.exposeBinding('gmDelete',(_,k)=>{store.delete(k);});await context.exposeBinding('gmList',()=>[...store.keys()]);
  await context.exposeBinding('gmOpen',(_,url)=>opened.push(url));
  await context.addInitScript(()=>{window.GM={getValue:gmGet,setValue:gmSet,deleteValue:gmDelete,listValues:gmList,openInTab:gmOpen};});
  await context.route('**/*',async route=>{
   const url=new URL(route.request().url());requests.push(url.pathname);
   if(url.pathname==='/api/auth/me')return route.fulfill({json:{role:'administrator'}});
   if(url.pathname.startsWith('/download/'))return route.fulfill({body:'d4:infod4:name6:Film 2ee',headers:{'content-type':'application/x-bittorrent'}});
   return route.fulfill({contentType:'text/html',body: url.hostname==='seed.example'?'<div id="workspace"></div>':'<a href="/download/1?passkey=private">Film 1</a><a href="/download/2?passkey=private">Film 2</a><a href="/rss?passkey=private">Mit RSS</a><a href="https://evil.example/download/3">Forkert</a>'});
  });
  const tracker=await context.newPage();tracker.on('pageerror',e=>errors.push(e.message));
  await tracker.goto('https://nordicbytes.org/torrents');await tracker.addScriptTag({content:source});
  const tab=tracker.getByRole('button',{name:'MediaSeed',exact:true});
  const box=await tab.boundingBox();
  assert(box.width<=24 && box.height>=44 && box.x+box.width===width);
  const touch=await context.newCDPSession(tracker);
  const x=box.x+box.width/2,y=box.y+box.height/2;
  await touch.send('Input.dispatchTouchEvent',{type:'touchStart',touchPoints:[{x,y}]});
  await touch.send('Input.dispatchTouchEvent',{type:'touchMove',touchPoints:[{x:x-60,y}]});
  await touch.send('Input.dispatchTouchEvent',{type:'touchEnd',touchPoints:[]});
  await tracker.getByRole('button',{name:'Luk',exact:true}).waitFor();

  assert.equal(await tracker.getByRole('button',{name:/Forkert/}).count(),0);
  await tracker.getByRole('button',{name:'Luk',exact:true}).click();assert.equal(store.size,0);
  await tracker.getByRole('button',{name:'MediaSeed',exact:true}).click();
  await tracker.getByRole('button',{name:'Film 2 · nordicbytes.org'}).click();
  await tracker.waitForFunction(()=>document.querySelector('mediaseed-safari').shadowRoot.textContent.includes('Linket er gemt'));
  assert.equal(store.size,1);assert(requests.includes('/download/2'));assert(!requests.includes('/download/1'));assert.deepEqual(opened,['https://seed.example']);
  assert(!(await tracker.locator('mediaseed-safari').innerText()).includes('passkey'));
  await tracker.getByRole('button',{name:'Mit RSS · nordicbytes.org'}).click();await tracker.waitForTimeout(100);assert.equal(store.size,2);assert(!requests.includes('/rss'));
  const seed=await context.newPage();seed.on('pageerror',e=>errors.push(e.message));await seed.goto('https://seed.example');
  await seed.evaluate(()=>{window.imports=[];document.addEventListener('mediaseed-import',e=>{const value=JSON.parse(e.detail);imports.push(value);document.dispatchEvent(new CustomEvent('mediaseed-import-result',{detail:JSON.stringify({id:value.id,opened:!window.blocked,error:'Afslut det åbne vindue.'})}));});window.blocked=true;});
  await seed.addScriptTag({content:source});await seed.getByRole('button',{name:/^MediaSeed/}).click();
  await seed.getByRole('button',{name:'Film 2.torrent',exact:true}).click();await seed.waitForTimeout(100);assert.equal(store.size,2);
  await seed.evaluate(()=>window.blocked=false);await seed.getByRole('button',{name:'Film 2.torrent',exact:true}).click();await seed.waitForTimeout(100);assert.equal(store.size,1);
  assert.equal(await seed.evaluate(()=>imports.at(-1).item.name),'Film 2.torrent');
  await seed.getByRole('button',{name:/^MediaSeed/}).click();await seed.getByRole('button',{name:'Åbn RSS-feed'}).click();await seed.waitForTimeout(100);assert.equal(store.size,0);
  const expired={origin:'https://seed.example',created:Date.now()-16*60000,transferId:'a'.repeat(36),kind:'rss',url:'https://nordicbytes.org/rss'};store.set('mediaseed:handoff:https://seed.example:'+expired.transferId,expired);
  await seed.getByRole('button',{name:/^MediaSeed/}).click();await seed.waitForTimeout(100);assert.equal(store.size,0);
  assert.equal(await seed.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false);assert.deepEqual(errors,[]);
  await seed.screenshot({path:'/tmp/mediaseed-userscript-'+width+'.png'});
  console.log(JSON.stringify({width,selectedSecondLink:true,rssNotFetched:true,busyPreserved:true,expiredCleared:true,errors}));await context.close();
 }
 await browser.close();
})().catch(e=>{console.error(e);process.exit(1)});
