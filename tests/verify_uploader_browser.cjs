// Real auth/proxy/duplicate/publication API against synthetic upstreams only.
const {chromium}=require(process.env.PLAYWRIGHT_MODULE);
const assert=require('node:assert/strict');
(async()=>{
 const browser=await chromium.launch({executablePath:'/usr/bin/chromium',args:['--no-sandbox']});
 try{for(const width of JSON.parse(process.env.UPLOAD_TEST_WIDTHS||'[1440,768,390,320]')){
  const context=await browser.newContext({viewport:{width,height:1050}}),base='http://127.0.0.1:15412';
  const status=await context.request.get(base+'/api/auth/status');
  if((await status.json()).needsSetup)assert.equal((await context.request.post(base+'/api/auth/setup',{data:{username:'tester',password:'synthetic-password-only'}})).status(),200);
  const login=await context.request.post(base+'/api/auth/login',{data:{username:'tester',password:'synthetic-password-only'}});assert.equal(login.status(),200);const {csrf}=await login.json();
  await context.request.post(base+'/__fixture/mode',{data:{duplicate:true,resetHistory:true}});
  const page=await context.newPage(),errors=[];
  page.on('pageerror',e=>errors.push(e.message));page.on('console',m=>{if(m.type()==='error')console.log('console',m.text());});
  await page.addInitScript(()=>{Object.defineProperty(navigator,'clipboard',{value:{writeText:async value=>{window.__copied=value;}}});window.EventSource=class extends EventTarget{close(){}};});
  await page.route('**/api/**',async route=>{
   const path=new URL(route.request().url()).pathname;
   if(path==='/api/auth/me')return route.fulfill({json:{csrf,role:'administrator',username:'Synthetic',language:'da'}});
   if(path.startsWith('/api/uploader')||path.startsWith('/api/upload/')||path.startsWith('/api/conversions')||path.startsWith('/api/auth/'))return route.continue();
   let data=[];
   if(path==='/api/dashboard')data={runtime:{ready:true,downloadsEnabled:true},queue:{active:0,limit:8,waiting:0},torrents:[]};
   if(path==='/api/activity')data={entries:[]};
   if(path==='/api/storage')data={locations:[]};
   return route.fulfill({json:data});
  });
  await page.goto(base+'/');await page.locator('#workspace').waitFor({state:'visible'});
  await page.locator('[data-view=conversions]').click();
  await page.locator('[data-conversion-view=history]').click();
  await page.locator('#conversion-completed').getByRole('button',{name:'Klargør upload'}).click();
  await page.locator('#uploader').waitFor({state:'visible'});
  assert.equal(await page.locator('#uploader iframe').count(),0);
  const frame=page.locator('#uploader-workspace');
  await frame.locator('#upload-files input').waitFor({timeout:10000}).catch(async e=>{console.log(JSON.stringify({errors,state:await page.locator('#uploader-state').textContent(),frames:await Promise.all(page.frames().map(async f=>({url:f.url(),text:await f.evaluate(()=>document.body?.innerText?.slice(0,2000)||'NO BODY')})))}));throw e;});
  assert.equal(await frame.locator('#upload-files input').isChecked(),true);
  await frame.locator('.conversion-review').getByText(/Der findes en teknisk tilsvarende/).first().waitFor({timeout:10000}).catch(async e=>{console.log(JSON.stringify({errors,frameText:await frame.innerText(),defined:await page.evaluate(()=>typeof window.MediaSeedUploaderReview)}));throw e;});
  assert.equal(await frame.evaluate(root=>Boolean(root.querySelector('.wizard-panel:not([hidden])').compareDocumentPosition(root.querySelector('.conversion-review'))&Node.DOCUMENT_POSITION_FOLLOWING)),true,'Upload form precedes comparison');
  await frame.locator('.conversion-review-resume').click();
  assert.equal(await frame.locator('.conversion-review-details').getAttribute('open'),null,'Review folds when continuing');
  assert.equal(await frame.locator('[name=media_mode]').inputValue(),'source');
  assert.equal(await frame.locator('[name=source_credit]').inputValue(),'Converted with NVIDIA HEVC by MDTech. Original source: Film.2025.2160p.BluRay.REMUX-Original');
  assert.equal(await frame.locator('[name=tmdb]').inputValue(),'12');
  assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true,'Parent overflow '+width);
  assert.equal(await frame.evaluate(e=>e.scrollWidth<=e.clientWidth+1),true,'Embedded overflow '+width);
  const folders=frame.locator('.folder-options summary');
  await folders.click();
  const search=frame.locator('.folder-options .folder-search input');
  await page.keyboard.press('Tab');
  await search.focus();
  assert.equal(await search.evaluate(input=>{
    const label=input.closest('label'), box=input.getBoundingClientRect();
    const style=getComputedStyle(input), ring=parseFloat(style.outlineWidth)+parseFloat(style.outlineOffset);
    const caption=document.createRange();
    caption.selectNodeContents(label.firstChild);
    return input.matches(':focus-visible') && parseFloat(style.outlineWidth)>0 &&
      box.top-caption.getBoundingClientRect().bottom>=ring+4 &&
      label.nextElementSibling.getBoundingClientRect().top-box.bottom>=ring+4;
  }),true,'Free space around the keyboard outline on folder search at '+width);
  await folders.click();
  await frame.locator('#upload-next').click();
  await frame.locator('#upload-identify-next').click();
  await frame.locator('[name=media_mode]').selectOption('in_place');
  assert.equal(await frame.locator('[name=include_nfo]').isEnabled(),true);
  assert.equal(await frame.locator('[name=include_nfo]').isChecked(),true);
  assert.equal(await frame.locator('#upload-destination-section').isHidden(),true);
  await frame.locator('#upload-location-next').click();
  const descriptionButtons=frame.locator('.description-actions > button');
  await descriptionButtons.first().waitFor({state:'visible'});
  assert.equal(await descriptionButtons.count(),2);
  assert.ok(await descriptionButtons.evaluateAll(buttons=>{
    const [copy,refresh]=buttons.map(button=>button.getBoundingClientRect());
    return Math.max(refresh.left-copy.right,refresh.top-copy.bottom)>=12;
  }),'Description actions still have space when wrapping at '+width);
  await frame.locator('#upload-settings-tab').click();
  await frame.locator('[name=source_service]').selectOption('none');
  await frame.locator('#upload-preview-tab').click();
  await frame.locator('#upload-description-next').click();
  const planned=frame.locator('#upload-final-preview');
  await planned.locator('.upload-rendered-description strong').first().waitFor();
  assert.match(await planned.innerText(),/20.00 Mbit\/s/);
  await planned.getByRole('tab',{name:'NFO',exact:true}).click();
  assert.match(await planned.locator('.upload-preview-nfo').innerText(),/24.00 Mbit\/s/);
  assert.doesNotMatch(await planned.locator('.upload-preview-nfo').innerText(),/Download service: None/);
  await planned.getByRole('tab',{name:'Filer og oplysninger'}).click();
  assert.match(await planned.locator('.upload-preview-files').innerText(),/MDTECH.mkv/);
  await planned.getByRole('tab',{name:'Screenshots'}).click();
  assert.match(await planned.getByRole('tabpanel').filter({visible:true}).innerText(),/klargøringen|fravalgt/);
  assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true,'Planned preview overflow '+width);
  await planned.getByRole('tab',{name:'Screenshots'}).press('Home');
  assert.equal(await planned.getByRole('tab',{name:'Beskrivelse',exact:true}).getAttribute('aria-selected'),'true');
  if(width===1440||width===390)await page.screenshot({path:'/tmp/mediaseed-planned-preview-'+width+'.png',fullPage:true});
  assert.equal(await page.evaluate(async()=>{const {renderBBCode}=await import('/static/upload-preview.js');const e=renderBBCode('[b]Safe[/b]<img src=x onerror=alert(1)>[url=javascript:alert(1)]bad[/url]');return e.querySelectorAll('img,script,a').length;}),0,'Preview never executes HTML or unsafe URLs');
  await frame.locator('#upload-indicator-3').click();
  await frame.locator('[name=media_mode]').selectOption('source');
  await frame.locator('#upload-indicator-1').click();
  const nested=frame.locator('#upload-files input');
  await frame.locator('#upload-location').selectOption('converted-movies');
  await page.waitForFunction(()=>document.querySelector('#upload-files input')?.value.startsWith('Konverteret/'));
  await nested.waitFor();
  assert.match(await nested.inputValue(),/^Konverteret\/Film\.2025/);
  await nested.check();
  await frame.locator('#upload-next').click();
  await frame.locator('#upload-new-upload').waitFor({state:'attached'});
  // Open the existing synthetic finished job, retaining the original uploader UI.
  await frame.locator('#upload-tools-panel').evaluate(e=>e.open=true);
  await frame.locator('#upload-history').evaluate(e=>e.open=true);
  await frame.locator('#upload-older-jobs .job-accordion').evaluate(e=>e.open=true);
  const title=frame.locator('#upload-older-jobs .job-accordion > summary').first();
  await page.keyboard.press('Tab');
  await title.focus();
  assert.ok(await title.evaluate(summary=>{
    const rect=summary.getBoundingClientRect(), accordion=summary.parentElement.getBoundingClientRect();
    const style=getComputedStyle(summary), ring=parseFloat(style.outlineWidth)+parseFloat(style.outlineOffset);
    return summary.matches(':focus-visible') && parseFloat(style.outlineWidth)>0 &&
      Math.min(rect.left-accordion.left,accordion.right-rect.right,rect.top-accordion.top,
        summary.nextElementSibling.getBoundingClientRect().top-rect.bottom)>=ring+4;
  }),'The job title outline clears the border and divider at '+width);
  const final=frame.locator('#upload-older-jobs .upload-package-preview');
  await page.route('**/asset/captain-quack.nfo',route=>route.fulfill({status:503,body:'Synthetic temporary failure'}),{times:1});
  await final.getByRole('tab',{name:'NFO',exact:true}).click();
  await final.getByRole('button',{name:'Prøv at hente NFO igen'}).click();
  await final.getByText('Den færdige NFO er indlæst.').waitFor();
  assert.equal(await final.locator('.upload-preview-nfo').innerText(),'Synthetic credits');
  await final.getByRole('button',{name:'Kopiér NFO',exact:true}).click();
  await page.waitForFunction(()=>window.__copied==='Synthetic credits');
  assert.equal((await context.request.get(base+await final.getByRole('link',{name:'Hent NFO (.nfo)',exact:true}).getAttribute('href'))).status(),200);
  await final.getByText('Original NFO · separat uploadbilag',{exact:true}).click();
  assert.equal((await context.request.get(base+await final.getByRole('link',{name:'Synthetic original.nfo',exact:true}).getAttribute('href'))).status(),200);
  await final.getByRole('tab',{name:'MediaInfo',exact:true}).click();
  await final.getByText('Den færdige MediaInfo er indlæst.').waitFor();
  await final.getByRole('button',{name:'Kopiér MediaInfo',exact:true}).click();
  await page.waitForFunction(()=>window.__copied.includes('Full synthetic HEVC MediaInfo'));
  assert.equal((await context.request.get(base+await final.getByRole('link',{name:'Hent samlet MediaInfo (.txt)',exact:true}).getAttribute('href'))).status(),200);
  await final.getByRole('tab',{name:'Screenshots',exact:true}).click();
  await final.locator('.upload-preview-images img').waitFor();
  await page.waitForFunction(()=>document.querySelector('.upload-preview-images img')?.naturalWidth>0);
  assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true,'Final preview overflow '+width);
  await final.getByRole('tab',{name:'Beskrivelse',exact:true}).click();
  assert.match(await final.locator('.upload-rendered-description').innerText(),/Synthetic description/);
  if(width===1440){
   await page.evaluate(()=>{navigator.clipboard.writeText=async()=>{throw Error('Synthetic clipboard denial');};});
   await final.getByRole('button',{name:'Kopiér beskrivelse',exact:true}).click();
   await final.getByText('Kunne ikke kopiere automatisk. Markér teksten og kopiér den manuelt.').waitFor();
   await page.evaluate(()=>{navigator.clipboard.writeText=async value=>{window.__copied=value;};});
  }
  await final.getByRole('button',{name:'Kopiér beskrivelse',exact:true}).click();
  await page.waitForFunction(()=>window.__copied==='Synthetic description with source credit');
  assert.equal((await context.request.get(base+await final.getByRole('link',{name:'Hent beskrivelse (.txt)',exact:true}).getAttribute('href'))).status(),200);
  assert.equal((await context.request.get(base+await final.getByRole('link',{name:'Hent torrentfil (.torrent)',exact:true}).getAttribute('href'))).status(),200);
  assert.equal(await frame.locator('#upload-older-jobs .job > details').count(),0,'No repeated attachment sections below preview');
  assert.equal(await frame.locator('#upload-older-jobs .job > p').count(),0,'No repeated instructions below preview');
  await final.getByRole('tab',{name:'Filer og oplysninger',exact:true}).click();
  assert.match(await final.innerText(),/ar \(SRT\)/);
  assert.match(await final.innerText(),/es \(SRT, PGS SDH\)/);
  await final.getByRole('button',{name:'Kopiér MediaSeed-gemmesti'}).click();
  await page.waitForFunction(()=>window.__copied.startsWith('/downloads/media/converted-movies'));
  await final.getByRole('tab',{name:'Beskrivelse',exact:true}).click();
  const review=frame.locator('#upload-older-jobs .uploader-review');
  await review.getByRole('heading',{name:'Manuel upload og seeding'}).waitFor();
  assert.equal(await review.getByRole('button',{name:'Upload til NordicBytes'}).count(),0,'No tracker API publication action');
  assert.equal(await review.getByRole('link',{name:'Åbn trackerens uploadside'}).getAttribute('href'),'https://nordicbytes.org/upload');
  await review.locator('details').first().evaluate(e=>e.open=true);
  await review.getByRole('button',{name:'Tjek dubletter'}).click();
  await review.getByText(/Der findes en teknisk tilsvarende/).first().waitFor();
  await review.locator('details').first().evaluate(e=>e.open=false);
  if(width===1440){
   await review.getByLabel('Torrent til seeding').selectOption('link');
   await review.getByLabel('Link til den færdige upload').fill('https://nordicbytes.org/torrents/9');
   assert.equal(await review.getByRole('button',{name:'Start seeding',exact:true}).isDisabled(),true);
   await review.locator('input[type=checkbox]').check();
   assert.equal(await review.getByRole('button',{name:'Start seeding',exact:true}).isEnabled(),true);
   await review.getByRole('button',{name:'Start seeding',exact:true}).click();
   await review.getByRole('status').filter({hasText:/Torrenten seeder/}).waitFor({timeout:45000});
   assert.equal((await(await context.request.get(base+'/__fixture/state')).json()).writes,0,'Manual flow never sends tracker POST');
   assert.equal((await(await context.request.get(base+'/__fixture/state')).json()).qbitWrites,1);
   assert.equal(await review.getByRole('button',{name:'Seeder',exact:true}).isDisabled(),true);
   // Clearing history must leave the conversion receipt usable by the uploader.
   await page.locator('[data-view=conversions]').click();
   await page.locator('[data-conversion-view=history]').click();
   await page.locator('#conversion-clear-history').click();
   await page.locator('#conversion-history-state').getByText(/poster fjernet/).waitFor();
   assert.equal(await page.locator('#conversion-completed .conversion-job').count(),0);
   const handoff=await context.request.get(base+'/api/uploader/conversions/'+'a'.repeat(32));assert.equal(handoff.status(),200);
   await page.locator('[data-view=uploader]').click();
  }
  if(width===1440||width===390)await page.screenshot({path:'/tmp/mediaseed-uploader-'+width+'.png',fullPage:true});
  assert.deepEqual(errors,[]);
  console.log(JSON.stringify({width,nativeUploader:true,conversionHandoff:true,sourceCredit:true,duplicateBlocked:true,manualSeeding:width===1440,noTrackerPost:true,conversionHistoryClear:true,plannedAndFinalPreview:true,copyFromPreview:true,allDownloads:true,noDuplicateSections:true,nfoAssetLoaded:true,nfoRetry:true,screenshotsLoaded:true,safeBBCode:true,errors}));
  await context.close();
 }}finally{await browser.close();}
})().catch(e=>{console.error(e);process.exit(1)});
