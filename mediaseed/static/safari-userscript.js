/* Userscripts transport: explicit selection and review; never starts downloads. */
async function startMediaSeedUserscript(seedOrigin) {
  const isSeed = location.origin === seedOrigin;
  const trackers = ['https://nordicbytes.org', 'https://sagmire.org'];
  if (window.top !== window || (!isSeed && !trackers.includes(location.origin))) return;
  if (typeof GM === 'undefined' || ['getValue','setValue','deleteValue','listValues','openInTab'].some(k => typeof GM[k] !== 'function')) return;
  const prefix = 'mediaseed:handoff:' + seedOrigin + ':';
  const ttl = 15 * 60 * 1000, MS = MediaSeedExtension;
  const host = document.createElement('mediaseed-safari');
  host.style.cssText='all:initial!important;position:fixed!important;right:env(safe-area-inset-right,0px)!important;top:50%!important;transform:translateY(-50%)!important;z-index:2147483646!important';
  const shadow = host.attachShadow({mode:'open'});
  const sheet = new CSSStyleSheet();
  sheet.replaceSync(':host{font:15px/1.45 system-ui;color:#e8f2f7}*{box-sizing:border-box}button{font:15px/1.45 system-ui;min-height:44px;padding:10px 14px;border:1px solid #32606a;border-radius:10px;background:#12333e;color:#e8f2f7;cursor:pointer}button:disabled{opacity:.6}button:focus-visible{outline:2px solid #20bed3}.panel{font:15px/1.45 system-ui;color:#e8f2f7;width:min(360px,calc(100vw - 24px));max-height:70vh;overflow:auto;background:#091d25;border:1px solid #32606a;border-radius:12px;padding:14px;box-shadow:0 8px 32px #0006}.items{display:grid;gap:8px}h2{font-size:18px;margin:0 0 12px}p{overflow-wrap:anywhere}.items button{text-align:left;overflow-wrap:anywhere}.close{float:right}[hidden]{display:none!important}');
  sheet.insertRule(`.edge-tab {
    width:24px;height:56px;min-height:0;padding:0;border-radius:9px 0 0 9px;
    font-size:0;touch-action:pan-y pinch-zoom;user-select:none;-webkit-user-select:none;
  }`);
  sheet.insertRule(`.edge-tab::before {
    content:'';display:inline-block;width:7px;height:7px;
    border:solid currentColor;border-width:0 0 2px 2px;transform:rotate(45deg);
  }`);
  sheet.insertRule('.panel{margin-right:6px;max-height:min(70vh,70dvh)}');
  shadow.adoptedStyleSheets=[sheet];
  const toggle=document.createElement('button');toggle.className='edge-tab';toggle.title='Åbn MediaSeed';toggle.textContent='MediaSeed';toggle.setAttribute('aria-expanded','false');
  const panel=document.createElement('section');panel.className='panel';panel.hidden=true;
  const close=document.createElement('button');close.className='close';close.textContent='Luk';
  const heading=document.createElement('h2');heading.textContent=isSeed?'Links fra Safari':'Send til MediaSeed';
  const status=document.createElement('p');status.setAttribute('role','status');
  const list=document.createElement('div');list.className='items';
  panel.append(close,heading,status,list);shadow.append(panel,toggle);document.documentElement.append(host);
  let busy=false;
  function message(text){status.textContent=text;}
  async function run(action){
    if(busy)return;busy=true;
    try{await action();}catch{message('Handlingen mislykkedes. Kontrollér login, forbindelsen og Userscripts-adgang. Du kan prøve igen.');}
    finally{busy=false;}
  }
  function button(label, action){const b=document.createElement('button');b.textContent=label;b.addEventListener('click',e=>{if(e.isTrusted)void run(action);});list.append(b);return b;}
  function valid(item, key){
    try{
      if(!item || item.origin!==seedOrigin || !Number.isFinite(item.created) || item.created>Date.now()+60000 || Date.now()-item.created>=ttl || !/^[a-f0-9-]{36}$/i.test(item.transferId) || key!==prefix+item.transferId)return false;
      if(item.kind==='file'){MS.file(item.name,MS.decode(item.base64));return true;}
      if(item.kind==='magnet'){MS.magnet(item.magnet);return true;}
      return item.kind==='rss' && trackers.includes(new URL(item.url).origin) && MS.sourceLink(item.url).kind==='rss';
    }catch{return false;}
  }
  async function pending(){
    const result=[];
    for(const key of await GM.listValues()){
      if(!key.startsWith(prefix))continue;
      const item=await GM.getValue(key);
      if(!valid(item,key)){await GM.deleteValue(key);continue;}
      result.push({key,item});
    }
    return result;
  }
  async function render(){
    list.replaceChildren();
    const queue=await pending();
    if(isSeed)toggle.textContent=queue.length?'MediaSeed · '+queue.length+' ventende':'MediaSeed';
    if(isSeed){
      message(queue.length?'Vælg et link. Gennemgå og bekræft derefter i MediaSeeds formular.':'Ingen ventende links. Åbn en trackerside og send et link derfra.');
      for(const {key,item} of queue){
        button(item.kind==='file'?item.name:item.kind==='rss'?'Åbn RSS-feed':'Åbn magnetlink',async()=>{
          const current=await GM.getValue(key);
          if(!valid(current,key)){await render();return;}
          const result=await mediaSeedBridge(seedOrigin,current);
          if(result.opened){await GM.deleteValue(key);await render();panel.hidden=true;toggle.hidden=false;toggle.setAttribute('aria-expanded','false');}
          else message(result.error || 'Afslut det åbne vindue i MediaSeed, og prøv igen.');
        });
      }
      if(queue.length)button('Ryd ventende links',async()=>{for(const {key} of await pending())await GM.deleteValue(key);await render();});
    }else{
      const links=mediaSeedPageLinks().filter(row=>row.url.startsWith('magnet:') || new URL(row.url).origin===location.origin);
      message(links.length?'Vælg det konkrete link, du vil sende.':'Ingen download- eller RSS-links fundet på siden. Åbn filmens detaljeside.');
      for(const row of links)button(row.label+' · '+row.host,async()=>{
        if((await pending()).length>=5){message('Der venter allerede fem links. Åbn MediaSeed og behandl dem først.');return;}
        message('Klargør link…');
        let item=MS.sourceLink(row.url);
        if(item.kind==='link')item={kind:'file',...await mediaSeedReadFile(item.url)};
        item={...item,origin:seedOrigin,created:Date.now(),transferId:crypto.randomUUID()};
        await GM.setValue(prefix+item.transferId,item);
        message('Linket er gemt i op til 15 minutter. Åbn MediaSeed og vælg det via MediaSeed-knappen.');
        try{await GM.openInTab(seedOrigin,false);}catch{message('Linket er gemt. Åbn selv MediaSeed i Safari, og tryk på MediaSeed-knappen.');}
      });
      button('Åbn MediaSeed',()=>GM.openInTab(seedOrigin,false));
    }
  }
  function openPanel() {
    if (!panel.hidden) return;
    panel.hidden=false;
    toggle.hidden=true;
    toggle.setAttribute('aria-expanded','true');
    close.focus({preventScroll:true});
    void run(render);
  }
  function closePanel() {
    panel.hidden=true;
    toggle.hidden=false;
    toggle.setAttribute('aria-expanded','false');
    toggle.focus({preventScroll:true});
  }
  let swipeStart=null;
  toggle.addEventListener('pointerdown',event=>{
    if (!event.isTrusted || !event.isPrimary || event.button!==0) return;
    swipeStart={id:event.pointerId,x:event.clientX,y:event.clientY};
    toggle.setPointerCapture(event.pointerId);
  });
  toggle.addEventListener('pointerup',event=>{
    if (!event.isTrusted || swipeStart?.id!==event.pointerId) return;
    const left=swipeStart.x-event.clientX;
    const vertical=Math.abs(swipeStart.y-event.clientY);
    swipeStart=null;
    if (left>=28 && left>vertical) openPanel();
  });
  toggle.addEventListener('lostpointercapture',()=>{swipeStart=null;});
  toggle.addEventListener('click',event=>{if(event.isTrusted)openPanel();});
  close.addEventListener('click',closePanel);
  panel.addEventListener('keydown',event=>{
    if(event.key==='Escape'){event.stopPropagation();closePanel();}
  });
  const queue=await pending();
  if(isSeed && queue.length)toggle.textContent='MediaSeed · '+queue.length+' ventende';
}
