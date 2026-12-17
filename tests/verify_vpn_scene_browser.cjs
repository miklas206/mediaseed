// Synthetic VPN evidence only: no real profiles, tunnels or downloads are changed.
const {chromium,webkit}=require(process.env.PLAYWRIGHT_MODULE||'@playwright/test');
const assert=require('node:assert/strict');
(async()=>{
 const browser = process.env.BROWSER === 'webkit' ? await webkit.launch() :
   await chromium.launch({executablePath:process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH || '/usr/bin/chromium',args:['--no-sandbox']});
 const origin=process.env.MEDIASEED_TEST_ORIGIN||'http://127.0.0.1:15392';
 for(const width of [1440,390,320]){
  const page=await browser.newPage({viewport:{width,height:1000},ignoreHTTPSErrors:true}),errors=[];let writes=0,putDelay=0;
  const profile='a'.repeat(24);
  const runtime=()=>({provider:'mediavpn',ready:true,downloadsEnabled:true,checkedAt:Date.now()/1000,country:'Sweden',publicIp:'203.0.113.7',forwardedPort:43210,integrationAvailable:true,profileId:profile,profiles:[{id:profile,name:'Synthetic VPN'}]});
  await page.addInitScript(()=>window.EventSource=class extends EventTarget{close(){}});
  page.on('pageerror',e=>errors.push(e.message));
  await page.route('**/api/**',async route=>{
   const request=route.request(),path=new URL(request.url()).pathname;let data=[];
   if(request.method()!=='GET'){writes++;await new Promise(resolve=>setTimeout(resolve,putDelay));}
   if(path==='/api/auth/status')data={needsSetup:false};
   if(path==='/api/auth/me')data={username:'synthetic',role:'administrator',language:'da',csrf:'synthetic'};
   if(path==='/api/dashboard')data={runtime:runtime(),queue:{active:1,limit:8,waiting:0},torrents:[{hash:'a'.repeat(40),name:'Synthetic torrent',state:'downloading',progress:.5,dlspeed:65536,upspeed:32768,size:2**30}]};
   if(path==='/api/vpn')data=runtime();
   if(path==='/api/client')data={name:'qBittorrent',version:'synthetic'};
   if(path==='/api/storage')data={locations:[],defaultLocation:null};
   if(path==='/api/activity')data={entries:[]};
   await route.fulfill({json:data});
  });
  await page.goto(origin+'/static/index.html');await page.locator('#torrents .torrent').waitFor();
  const flow=page.locator('#download-flow'),vpnFlow=page.locator('#connection-flow');
  assert.equal(await flow.getAttribute('data-state'),'active');
  assert(await flow.locator('.traffic-packet').count()>0);
  assert.equal(await flow.locator('.route-vpn .route-icon').evaluate(e=>getComputedStyle(e,'::before').animationName),'vpn-heartbeat');
  // Sample the painted paths, including their direction. A class alone would
  // miss a browser that parks the packets at the left of the card.
  const packets = flow.locator('.traffic-packet');
  await flow.scrollIntoViewIfNeeded();
  await page.waitForFunction(() => document.querySelector('.tunnel-download .tunnel-rail')?.getTotalLength() > 0);
  const alignment = () => packets.evaluateAll(nodes => nodes.map(node => {
    const rect=node.getBoundingClientRect();
    const up = node.parentElement.classList.contains('packet-lane-upload');
    const rail = document.querySelector('#download-flow .tunnel-' + (up ? 'upload' : 'download') + ' .tunnel-rail');
    const style = getComputedStyle(node);
    const progress = parseFloat(style.offsetDistance);
    const position = rail.getPointAtLength(rail.getTotalLength()*progress/100).matrixTransform(rail.getScreenCTM());
    return {up,progress,x:rect.x+rect.width/2,y:rect.y+rect.height/2,
      error:Math.hypot(rect.x+rect.width/2-position.x, rect.y+rect.height/2-position.y)};
  }));
  const start = await alignment();
  await page.waitForTimeout(170);
  const end = await alignment();
  assert.ok(end.length >= 2 && end.every(p => p.error < 2), 'Packets follow both paths ' + JSON.stringify(end));
  for (const up of [false,true]) {
    const i=end.findIndex(p => p.up===up);
    const advance=(100 + (end[i].progress - start[i].progress)*(up ? -1 : 1))%100;
    assert.ok(advance > 0 && advance < 35, 'Direction ' + JSON.stringify({up,advance}));
  }
  await page.emulateMedia({reducedMotion:'reduce'});
  const still = await alignment();
  await page.waitForTimeout(100);
  assert.deepEqual(await alignment(), still);
  assert.equal(await flow.locator('.route-vpn .route-icon').evaluate(e=>getComputedStyle(e,'::after').animationName),'none');
  await page.emulateMedia({reducedMotion:'no-preference'});
  await page.evaluate(()=>{lastTorrentSample = Date.now() - 31000; expireConnection();});
  assert.equal(await packets.count(),0,'An expired sample cannot animate a fresh VPN');
  assert.equal(await flow.locator('.route-vpn .route-icon').evaluate(e=>getComputedStyle(e,'::after').animationName),'none');
  await page.evaluate(()=>refresh());
  await page.evaluate(status=>{downloadsEnabled=false;renderConnection(status);},runtime());
  assert.equal(await flow.getAttribute('data-state'),'unknown');
  assert.equal(await packets.count(),0,'The VPN tab alone cannot enable queue traffic');
  assert.ok(await page.locator('#queue-evidence').isVisible());
  await page.evaluate(()=>refresh());
  await flow.locator('.flow-details').click();
  await page.waitForFunction(()=>document.querySelector('#vpn-status').textContent==='Verificeret');
  assert.equal(await flow.isVisible(),false);
  assert.equal(await vpnFlow.locator('.tunnel-signal').count(),2);
  assert.equal(await vpnFlow.locator('.tunnel-upload .tunnel-signal').evaluate(e=>getComputedStyle(e).animationDirection),'normal');
  assert.equal(await vpnFlow.locator('.tunnel-download .tunnel-signal').evaluate(e=>getComputedStyle(e).animationDirection),'reverse');
  const details=page.locator('.vpn-connection-details');assert.equal(await details.evaluate(e=>e.open),false);
  await details.locator('summary').focus();await page.keyboard.press('Enter');
  assert.equal(await page.locator('#connection-ip').isVisible(),true);
  await page.evaluate(()=>refreshVpn());assert.equal(await details.evaluate(e=>e.open),true);
  assert.equal(await details.locator('summary').evaluate(e=>document.activeElement===e),true);
  assert.equal(await page.locator('#connection-ip').textContent(),'203.0.113.7');
  for(const theme of ['midnight-glass','soft-orbit','precision-terminal','floating-layers','edge-signal','classic','light']){
   await page.evaluate(value=>MediaAppTheme.apply(value),theme);assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth+1),false,theme+' '+width);
  }
  await page.evaluate(()=>MediaAppTheme.apply('midnight-glass'));
  await page.locator('#connection-flow').screenshot({path:`/tmp/mediaseed-step3-vpn-${width}.png`});
  // Expiring evidence must clear *all* verified labels, traffic and shield motion.
  await page.evaluate(()=>{vpnFreshUntil=Date.now()-1;expireConnection();});
  assert.equal(await vpnFlow.getAttribute('data-state'),'unknown');assert.match(await page.locator('#vpn-status').textContent(),/kan ikke verificeres/);
  assert.equal(await vpnFlow.getAttribute('data-download'),'false');
  assert.equal(await vpnFlow.locator('.tunnel-signal:visible').count(),0);
  assert.equal(await vpnFlow.locator('.connection-vpn .connection-icon').evaluate(e=>getComputedStyle(e,'::after').animationName),'none');
  assert.equal(await vpnFlow.locator('.connection-vpn .connection-icon').evaluate(e=>getComputedStyle(e,'::before').animationName),'none');
  await page.evaluate(()=>renderConnection({provider:'mediavpn',ready:false,downloadsEnabled:false}));assert.equal(await vpnFlow.getAttribute('data-state'),'blocked');
  await page.evaluate(()=>renderConnection({provider:null,ready:false}));assert.equal(await vpnFlow.getAttribute('data-state'),'disconnected');
  assert.equal(writes,0,'Rendering and polling must not change a VPN');
  // Explicit save alone shows connecting, while fresh background checks stay blocked.
  await page.evaluate(()=>refreshVpn());putDelay=1200;
  await page.locator('#vpn-connect').click();
  await page.waitForFunction(()=>document.querySelector('#connection-flow').dataset.state==='connecting');
  await page.evaluate(()=>refresh());assert.equal(await vpnFlow.getAttribute('data-state'),'connecting');
  assert.equal(await page.locator('#vpn-downloads').textContent(),'Blokeret');
  await page.waitForFunction(()=>document.querySelector('#connection-flow').dataset.state==='active');assert.equal(writes,1);
  await page.evaluate(()=>{document.documentElement.dataset.reducedMotion='true';});
  assert.equal(await vpnFlow.locator('.connection-vpn .connection-icon').evaluate(e=>getComputedStyle(e,'::before').animationName),'none');
  await page.evaluate(()=>delete document.documentElement.dataset.reducedMotion);await page.emulateMedia({reducedMotion:'reduce'});
  assert.equal(await vpnFlow.locator('.connection-vpn .connection-icon').evaluate(e=>getComputedStyle(e,'::before').animationName),'none');
  await page.emulateMedia({reducedMotion:'no-preference'});
  await page.evaluate(()=>{Object.defineProperty(document,'hidden',{configurable:true,value:true});document.dispatchEvent(new Event('visibilitychange'));});
  assert.equal(await vpnFlow.locator('.connection-vpn .connection-icon').evaluate(e=>getComputedStyle(e,'::before').animationPlayState),'paused');
  assert.equal(await page.locator('#seed-overview').count(),0);assert.deepEqual(errors,[]);
  console.log(JSON.stringify({width,states:5,freshEvidence:true,foldableDetails:true,keyboardFocus:true,themes:7,reducedMotion:true,backgroundPaused:true,explicitSaveOnly:true,errors}));await page.close();
 }
 await browser.close();
})().catch(e=>{console.error(e);process.exit(1)});
