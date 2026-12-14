const {chromium}=require('@playwright/test'),fs=require('node:fs'),assert=require('node:assert/strict');
(async()=>{const browser=await chromium.launch({executablePath:process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH,args:['--no-sandbox']});
for(const [name,ua,mobile] of [['safari','Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 Version/18.0 Mobile/15 Safari/604.1',true],['chrome-ios','Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 CriOS/140.0 Mobile/15 Safari/604.1',true],['desktop','Mozilla/5.0 Chrome/140.0 Safari/537.36',false]]){
 const p=await browser.newPage({userAgent:ua,viewport:{width:mobile?390:1280,height:844}});let downloads=0;p.on('download',()=>downloads++);
 await p.route('**/*',r=>r.fulfill({contentType:'text/html',body:'<html lang="da"><header class="topbar"><a class="browser-extension-link" href="/static/extensions.html">Browserudvidelse</a></header></html>'}));
 await p.goto('https://seed.example');await p.addScriptTag({content:fs.readFileSync(require('node:path').resolve(__dirname, '../mediaseed/static/themes/theme.js'),'utf8')});
 await p.locator('.app-settings-button').click();const link=p.locator('.settings-extension-download');
 if(mobile){assert.equal(await link.getAttribute('download'),null);assert.equal(await link.getAttribute('href'),'/static/extensions.html#iphone-setup');await link.click();assert(p.url().endsWith('/static/extensions.html#iphone-setup'));assert.equal(downloads,0);}
 else{assert.equal(await link.getAttribute('href'),'/static/extensions/mediaseed-chromium.zip');await p.locator('.settings-extension-browser').selectOption('safari');assert.equal(await link.getAttribute('download'),null);}
 console.log(name+': passed');await p.close();
}await browser.close();})().catch(e=>{console.error(e);process.exit(1)});
