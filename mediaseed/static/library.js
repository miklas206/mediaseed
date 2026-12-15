/* MediaSeed and MediaUpload share receipt states and safe DOM rendering. */
(() => {
  const local = null;
  let call, report, tr, mount, picker, timer, enabled=false;
  const explanations={
    empty:"Create a library in the media server first.",
    missing:"Install the media server in MediaHub first.",
    setup:"Connect this app through its MediaHub installer to choose a library.",
    key:"Open Jellyfin in MediaHub and verify its library API key.",
    offline:"Check the connection to MediaHub and the media server. The file stays in place.",
    stopped:"Start the media server in MediaHub, then reload the libraries.",
    storage:"Choose a writable, shared media folder in MediaHub. Check that the drive is connected.",
    unmapped:"No library shares a writable media folder with this app. Check the folders in MediaHub.",
    file:"Check that the original file is complete and still in the selected folder.",
    changed:"The library mapping changed. Check its folders in MediaHub before retrying."
  };
  const make=(tag,label,style)=>{
    const el=document.createElement(tag);
    if(label!==undefined) el.textContent=label;
    if(style) el.className=style;
    return el;
  };
  const button=(label,action)=>{
    const el=make('button',label);
    el.type='button';
    el.onclick=async()=>{
      if(el.disabled)return;
      el.disabled=true;
      try{await action();}catch(e){report(new Error(tr(e.message)));}finally{el.disabled=false;}
    };
    return el;
  };
  function choose(target,purpose,apply) {
    const section=make('section',undefined,'library-picker');
    const which=make('select'),choices=make('select'),confirm=make('input');
    const label=make('label',tr("Media library")),names=make('label',tr("Choose library"));
    const status=make('p',undefined,'library-hint'),approval=make('label',undefined,'library-approve');
    const text=make('span');
    const reload=button(tr("Reload libraries"),load);
    confirm.type="checkbox";
    status.setAttribute('role','status');
    approval.append(confirm,text);
    for(const [id,title] of [['',tr(purpose==='download'?'Use the selected folder':'Choose server')],['plex','Plex'],['jellyfin','Jellyfin']]){
      which.append(new Option(title,id));
    }
    which.dataset.libraryServer=purpose;
    choices.dataset.libraryChoice=purpose;
    label.append(which);
    names.append(choices);
    section.append(label,names,status,approval,reload);
    target.prepend(section);
    let list=[],selected=null,request=0;
    function reset(){
      request++;
      selected=null;list=[];confirm.checked=false;
      names.hidden=approval.hidden=reload.hidden=status.hidden=true;
      status.textContent='';
      choices.replaceChildren(new Option(tr("Choose library"),""));
    }
    async function load(){
      reset();
      const seq=request;
      if(!which.value)return;
      status.hidden=false;status.textContent=tr("Checking shared folders…");
      let reply;
      try {
        reply=await call("library/catalog?purpose="+purpose+"&provider="+which.value);
      } catch { reply={state:'offline',libraries:[]}; }
      if(seq!==request)return;
      list=reply.libraries||[];
      if(!list.length){
        reload.hidden=false;
        status.textContent=tr(purpose==='upload' && reply.state==='storage' ? 'Select an export library in MediaHub under MediaUpload and install the update.' : explanations[reply.state]||explanations.offline);
        return;
      }
      names.hidden=false;
      for(const row of list)choices.append(new Option(row.name+" · "+row.path,row.id));
      status.hidden=true;
    }
    which.onchange=load;
    choices.onchange=async()=>{
      const seq=++request;
      selected=null;confirm.checked=false;approval.hidden=true;
      const item=list.find(row=>row.id===choices.value);
      if(!item){status.hidden=true;return;}
      status.textContent=tr("Checking shared folders…");status.hidden=false;
      try{await apply(item);}
      catch(error){if(seq===request)status.textContent=tr(error.message);return;}
      if(seq!==request)return;
      selected=item;
      status.textContent=tr("Writable folder")+" · "+item.name+" → "+item.path;
      text.textContent=tr(purpose==='download'?"Save to this folder and request a scan when complete":"Use this folder and request a scan when the file is ready");
      approval.hidden=false;
    };
    reset();
    return {
      enabled:()=>!!which.value,
      reset(){which.value='';reset();},
      selection(location,folder) {
        if(!which.value && purpose==='download')return null;
        if(!selected || !confirm.checked || (location!==undefined && (location!==selected.location || folder!==selected.folder))) {
          throw new Error(tr("Confirm the library folder"));
        }
        return {provider:selected.provider,choice:selected.id,confirmed:true};
      }
    };
  }
  async function step(id,action){
    await call('library/receipts/'+id,{action});
    await refresh(true);
  }
  function card(row){
    const box=make('article',undefined,'library-receipt');
    box.dataset.state=row.state;
    box.append(make('strong',(row.provider==='plex'?'Plex':'Jellyfin')+' · '+row.name),
      make('p',row.path+(row.file?'/'+row.file:''),'library-hint'));
    if(row.count>1)box.append(make('p',tr("Checking the largest video in this set.")+' · '+row.count,'library-hint'));
    const stages=make('ol');
    const index=['waiting','saved','requested','found'].indexOf(row.state);
    for(const [n,title] of ["File saved","Scan requested","Found in library"].entries()){
      const node=make('li',(index>n?'✓ ':'')+tr(title));
      if(index>n)node.className='library-ok';
      if(index===n)node.setAttribute('aria-current','step');
      stages.append(node);
    }
    box.append(stages);
    if(row.issue)box.append(make('p',tr(explanations[row.issue]||explanations.offline),'library-warning'));
    else if(!index)box.append(make('p',tr("Waiting for the completed file"),'library-hint'));
    if(row.state!=='found'){
      const controls=make('div',undefined,'library-actions');
      if(index!==1)controls.append(button(tr(index===2?"Check library":"Check file"),()=>step(row.id,index===2?'check':'progress')));
      if(index>0)controls.append(button(tr("Retry scan without copying"),()=>step(row.id,'retry')));
      box.append(controls);
      if(index===2 && row.provider==='jellyfin'){
        const more=make('details');
        more.append(make('summary',tr("Still missing in Jellyfin?")),make('p',tr("An empty library may need a full scan. This checks all Jellyfin libraries and can take some time.")),
        button(tr("Scan all Jellyfin libraries"),()=>step(row.id,'jellyfin-all')));
        box.append(more);
      }
    }
    return box;
  }
  let previous='',busy=false,generation=0;
  async function refresh(expand=false){
    if(!enabled || busy || !mount)return;
    const seq=generation;
    busy=true;
    try{
      const data=await call('library/receipts');
      if(seq!==generation || !data?.receipts)return;
      const rows=data.receipts;
      const signature=JSON.stringify(rows);
      if(signature!==previous){
        const open=mount.open || expand || (!previous && rows.some(r=>r.state!=='found'));
        previous=signature;
        const summary=make('summary',tr("Library receipts")+' · '+rows.length);
        const focus=mount.contains(document.activeElement)?[...mount.querySelectorAll('button')].indexOf(document.activeElement):-1;
        mount.replaceChildren(summary,...rows.map(card));mount.hidden=!rows.length;
        mount.open=open;
        if(focus>=0)mount.querySelectorAll('button')[focus]?.focus({preventScroll:true});
      }else if(expand)mount.open=true;
      clearTimeout(timer);
      if(rows.some(r=>r.state!=='found' && !r.issue))timer=setTimeout(()=>void refresh(),8000);
    }catch(error){
      if(expand)report(error);
      if(previous && seq===generation)timer=setTimeout(()=>void refresh(),20000);
    }finally{busy=false;}
  }
  function start(options){
    generation++;clearTimeout(timer);
    call=options.call;report=options.report;
    tr=options.translate||(key=>local?.[key]||key);
    enabled=!!options.enabled;
    mount?.remove();mount=null;
    previous='';picker=null;
    document.querySelectorAll('.download-location .library-picker').forEach(el=>el.remove());
    if(!enabled)return;
    mount=make('details',undefined,'library-history');mount.hidden=true;
    document.querySelector(options.anchor)?.after(mount);
    void refresh();
  }
  function download(apply){
    if(!enabled)return;
    if(!picker)picker=choose(document.querySelector('.download-location'),'download',apply);
    picker.reset();
  }
  function valid(location,folder){
    try{picker?.selection(location,folder);return true;}
    catch(error){report(error);return false;}
  }
  function upload(target,job){
    if(!enabled || job.state!=='done'||['source','in_place'].includes(job.mediaMode))return;
    const box=make('details',undefined,'library-export');
    box.append(make('summary',tr("Publish to a media library")));
    const inner=make('div');
    box.append(inner);target.append(box);
    const select=choose(inner,'upload',async item=>{
      const same=job.destination?.location===item.location && (!item.folder || job.destination.folder===item.folder || job.destination.folder?.startsWith(item.folder+'/'));
      action.textContent=tr(same?"Scan saved file":"Copy once and request scan");
    });
    const action=button(tr("Copy once and request scan"),async()=>{
      await call("library/upload/"+job.id,select.selection());
      await refresh(true);
      mount?.scrollIntoView({block:'nearest'});
    });
    inner.append(action);
  }
  window.MediaLibrary={start,refresh,download,upload,valid,reset:()=>picker?.reset(),
    selected:(location,folder)=>picker?.selection(location,folder)};
})();
