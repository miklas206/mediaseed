/* Conversion workspace. Writes require explicit user actions. */
(() => {
 const page=document.querySelector('#conversions');if(!page)return;
 const $=id=>document.getElementById(id), selected=new Map();
 let running=false,timer,selectionVersion=0,lastAdvice='',latestJobs=null,latestAdvice=null;
 const pages={},expanded=new Set();
 let historyFilter='all';
 const historyGroups={all:'Vis alle',kept:'Original bevaret',pending:'Fjernelse i gang',removed:'Original slettet',issues:'Fejl eller annulleret',discarded:'Konverteret slettet'};
 function historyGroup(job){
  if(job.convertedRemoval?.status==='removed')return 'discarded';
  if(job.convertedRemoval?.status==='pending')return 'pending';
  if(job.status!=='complete')return 'issues';
  if(job.originalRemoval?.status==='removed')return 'removed';
  if(job.originalRemoval?.status==='pending')return 'pending';
  return 'kept';
 }
 const phase={queued:'I kø',encoding:'Konverterer',muxing:'Muxer',verifying:'Kontrollerer',ready:'Publicerer',complete:'Færdig',cancelled:'Annulleret',error:'Kræver kontrol'};
 const btn=(label,action)=>{const b=element('button',label);b.type='button';b.onclick=action;return b;};
 const mutate=()=>typeof appRole!=='undefined'&&appRole!=='viewer';
 const duration=v=>v==null?'—':v>=3600?Math.floor(v/3600)+' t '+Math.round(v%3600/60)+' min':Math.max(1,Math.round(v/60))+' min';
 function view(name){
  for(const [key,id] of [['find','conversion-advice-panel'],['library','conversion-library-panel'],['queue','conversion-work-panel'],['history','conversion-history-panel']])$(id).hidden=key!==name;
  for(const button of page.querySelectorAll('[data-conversion-view]'))button.setAttribute('aria-pressed',String(button.dataset.conversionView===name));
 }
 for(const button of page.querySelectorAll('[data-conversion-view]'))button.onclick=()=>view(button.dataset.conversionView);
 window.addEventListener('conversion-queued',()=>view('queue'));
 function paged(id,rows,render,empty){
  const container=$(id),count=Math.max(1,Math.ceil(rows.length/5));
  pages[id]=Math.min(pages[id]||1,count);
  const start=(pages[id]-1)*5;
  const focus=document.activeElement,jobId=focus?.closest('[data-job]')?.dataset.job;
  const focusIndex=jobId?[...focus.closest('[data-job]').querySelectorAll('button,summary')].indexOf(focus):-1;
  container.replaceChildren(...(rows.length?rows.slice(start,start+5).map(render):[element('p',empty,'muted')]));
  if(jobId&&focusIndex>=0)[...container.querySelectorAll('[data-job]')].find(e=>e.dataset.job===jobId)?.querySelectorAll('button,summary')[focusIndex]?.focus({preventScroll:true});
  let pager=$(id+'-pages');
  if(!pager){
   pager=element('nav',undefined,'conversion-pagination');pager.id=id+'-pages';pager.setAttribute('aria-label','Bladr i listen');
   pager.append(btn('Forrige',()=>{pages[id]--;paged(id,pager.rows,pager.render,pager.empty);}),element('span'),btn('Næste',()=>{pages[id]++;paged(id,pager.rows,pager.render,pager.empty);}));container.after(pager);
  }
  Object.assign(pager,{rows,render,empty});pager.hidden=count<=1;
  pager.children[0].disabled=pages[id]===1;pager.children[2].disabled=pages[id]===count;
  pager.children[1].textContent='Side '+pages[id]+' af '+count+' · '+rows.length+' i alt';
 }
 $('conversion-advice-search').oninput=()=>{pages['conversion-recommendations']=1;lastAdvice='';if(latestAdvice)recommendations(latestAdvice);};
 $('conversion-history-search').oninput=()=>{pages['conversion-completed']=1;if(latestJobs)jobs(latestJobs);};
 async function removeCopy(job){await MediaSeedCopyRemoval.open(job,refresh);}
 async function removeOriginal(job){
  const dialog=element('dialog',undefined,'media-conversion-dialog conversion-remove-dialog');
  dialog.setAttribute('aria-label','Fjern original');dialog.append(element('h2','Fjern original'));
  const status=element('p','Kontrollerer originalen og den færdige konverterede kopi…');status.setAttribute('role','status');
  const content=element('div'),close=btn('Luk',()=>dialog.close());let sending=false;
  let statusTimer,startedAt;
  const progress=element('div',undefined,'conversion-removal-progress'),steps=element('ol'),updated=element('p',undefined,'muted');
  progress.hidden=true;progress.append(steps,updated);
  const updateNow=btn('Opdater status',()=>void poll());updateNow.hidden=true;
  function showProgress(result){
   startedAt=result.requestedAt||startedAt||Date.now()/1000;
   const done=result.status==='removed',clientGone=done||['files','storage'].includes(result.phase);
   status.textContent=result.message;
   progress.hidden=false;updateNow.hidden=done;
   steps.replaceChildren(element('li',clientGone?'Torrent fjernet fra klienten ✓':'Afventer bekræftelse fra torrentklienten…'),element('li',done?'Alle originalfiler er fjernet ✓':result.phase==='storage'?'Lagerkontrol kræver opmærksomhed':result.phase==='files'?result.remainingFiles+' af '+result.totalFiles+' originalfiler er stadig til stede':'Kontrol af originalfiler afventer…'));
   const elapsed=Math.max(0,Math.round((result.removedAt||Date.now()/1000)-startedAt));
   updated.textContent=(done?'Afsluttet':'Kontrolleret')+' kl. '+new Date((result.checkedAt||result.removedAt||Date.now()/1000)*1000).toLocaleTimeString('da-DK')+' · '+elapsed+' sek. siden bestilling'+(!done&&elapsed>=30?' · Det tager længere tid end normalt. Status kontrolleres fortsat; sletningen bestilles ikke igen.':'');
   close.textContent=done?'Færdig':'Luk';
  }
  async function poll(){
   clearTimeout(statusTimer);if(!dialog.open)return;updateNow.disabled=true;
   try{
    const result=await api('conversions/'+job.id+'/original');if(!dialog.open)return;
    if(!['pending','removed'].includes(result.status)){status.textContent='Ingen igangværende fjernelse er registreret. Luk dialogen og åbn gennemgangen igen, hvis du vil forsøge på ny.';return;}
    showProgress(result);
    if(result.status==='pending')statusTimer=setTimeout(poll,2000);
    else if(result.status==='removed')void refresh();
   }catch(error){if(!dialog.open)return;status.textContent='Status kunne ikke kontrolleres: '+error.message+' Sletningen bestilles ikke igen.';updateNow.hidden=false;statusTimer=setTimeout(poll,4000);}
   finally{updateNow.disabled=false;}
  }
  dialog.append(content,status,progress,updateNow,close);document.body.append(dialog);dialog.addEventListener('close',()=>{clearTimeout(statusTimer);dialog.remove();},{once:true});dialog.addEventListener('cancel',e=>{if(sending)e.preventDefault();});dialog.showModal();
  try{
   const plan=await api('conversions/'+job.id+'/original');
   if(plan.status!=='ready'){showProgress(plan);if(plan.status==='pending')void poll();return;}
   content.append(element('h3',plan.name),element('p','MediaSeed stopper selv originalens seeding, fjerner torrenten fra klienten og sletter dens filer permanent.'));
   content.append(element('p',plan.sourceFolder,'conversion-path'),element('p',plan.fileCount+' filer · '+bytes(plan.deleteBytes)));
   const files=element('details');files.append(element('summary','Vis originalfilerne'));const list=element('ul');for(const name of plan.files)list.append(element('li',name));if(plan.fileCount>plan.files.length)list.append(element('li','… og '+(plan.fileCount-plan.files.length)+' flere filer'));files.append(list);content.append(files);
   content.append(element('p','Den konverterede kopi og dens kildeoplysninger bevares. Du kan klargøre upload og starte seeding bagefter. Hvis kopien allerede seeder, fortsætter den.'),element('p',plan.convertedFolder,'conversion-path muted'));
   const form=element('form'),label=element('label',undefined,'conversion-remove-confirm'),check=element('input');check.type='checkbox';check.required=true;
   label.append(check,element('span','Jeg vil stoppe originalens seeding og slette alle dens filer. Jeg har kontrolleret trackerens seedkrav.'));
   const submit=element('button','Fjern original og filer');submit.type='submit';submit.className='danger';submit.disabled=true;check.onchange=()=>{submit.disabled=!check.checked;};
   form.append(label,submit);content.append(form);status.textContent='Sletningen kan ikke fortrydes.';
   form.onsubmit=async e=>{e.preventDefault();if(!check.checked||sending)return;sending=true;submit.disabled=true;check.disabled=true;close.disabled=true;status.textContent='Stopper originalens seeding og fjerner derefter originalen…';
    try{const result=await api('conversions/'+job.id+'/original/remove',{confirmed:true,confirmation:plan.confirmation});showProgress(result);form.remove();void poll();void refresh();}
    catch(error){status.textContent=error.message+' Kontrollér status før et nyt forsøg.';form.remove();updateNow.hidden=false;void poll();void refresh();}
    finally{sending=false;close.disabled=false;}
   };
  }catch(error){status.textContent=error.message;}
 }
 function jobCard(job){
  const card=element('article',undefined,'conversion-job');card.dataset.job=job.id;
  const finished=['complete','error','cancelled'].includes(job.status),deleted=job.convertedRemoval?.status==='removed',deleting=job.convertedRemoval?.status==='pending';
  const heading=element('div',undefined,'conversion-job-heading');heading.append(element('h3',job.name));card.append(heading);
  if(finished)card.classList.add('conversion-history-row');
  if(['complete','error','cancelled'].includes(job.status)){const group=historyGroup(job);heading.append(element('span',job.kind==='mux'&&group==='kept'?'Originaler bevaret · mux':historyGroups[group],'conversion-history-badge conversion-history-'+group));}
  const metadata=element('p',(job.cancelling?'Annullerer…':phase[job.status]||job.status)+(job.kind==='mux'?' · Mux uden genkodning · 1 video':' · '+job.bitrate+' Mbit/s · '+job.fileCount+(job.fileCount===1?' video':' videoer'))+(job.queuePosition?' · Plads '+job.queuePosition+' i køen':''),'muted');
  if(!finished)card.append(metadata);
  if(['encoding','muxing','verifying','ready'].includes(job.status)){
   const progress=element('progress');progress.max=100;progress.value=Number(job.progress)||0;progress.setAttribute('aria-label','Konverteringsfremdrift');
   card.append(progress,element('p',Math.round(job.progress||0)+' % · '+(job.worker||'Server · NVIDIA')+(job.fps?' · '+job.fps+' fps':'')+(job.etaSeconds!=null?' · ca. '+duration(job.etaSeconds)+' tilbage på denne video':'')));
   if(job.currentFile)card.append(element('p',job.currentFile,'conversion-path muted'));
   if(job.updated&&Date.now()/1000-job.updated>30)card.append(element('p','Status er ikke opdateret for nylig. Kontrollér serverforbindelsen.','muted'));
  }
  if(job.pcPhase)window.MediaSeedPCs?.describe(card,job);
  const details=element('details',undefined,'conversion-job-details');details.append(element('summary','Detaljer og placering'));if(finished)details.append(metadata);details.open=expanded.has(job.id);
  details.addEventListener('toggle',()=>{if(!details.isConnected)return;if(details.open)expanded.add(job.id);else expanded.delete(job.id);});
  if(job.kind==='mux')details.append(element('p','Lyd: '+job.muxAudio+' · Fra: '+job.donorName,'conversion-path muted'));
  else details.append(element('p',MediaSeedConversionOptions.summary(job.options)+(job.audioAc3?' · Ekstra AC-3':'')+(Object.keys(job.audioTracks||{}).length?' · Individuelle lydvalg':''),'muted'));
  details.append(element('p',job.destination,'conversion-path muted'));card.append(details);
  if(job.status==='complete'&&mutate()&&!deleted){
   const actions=element('div',undefined,'conversion-job-actions');if(!deleting)actions.append(btn('Klargør upload',()=>window.dispatchEvent(new CustomEvent('uploader-open',{detail:{conversion:job.id}}))));
   if(job.originalRemoval?.status==='pending')actions.append(btn('Vis fjernelsesstatus',()=>removeOriginal(job)));
   if(!deleting&&job.kind!=='library'&&job.kind!=='mux'&&!['pending','removed'].includes(job.originalRemoval?.status)){const remove=btn('Fjern original',()=>removeOriginal(job));remove.className='danger';actions.append(remove);}
   if(job.kind!=='mux'&&job.originalRemoval?.status!=='pending'){const discard=btn(deleting?'Fortsæt sletning af kopi':'Slet konverteret kopi',()=>removeCopy(job));discard.className='danger conversion-discard';actions.append(discard);}
   card.append(actions);
  }
  if(job.originalRemoval?.message)details.append(element('p',job.originalRemoval.message,job.originalRemoval.status==='removed'?'conversion-saving':'muted'));
  if(job.status==='complete'&&!deleted&&job.kind!=='mux')details.append(element('p',(job.originalRemoval?.status==='removed'?'Besparelse i forhold til original: ':'Mulig besparelse efter fjernelse af original: ')+bytes(job.potentialSavingBytes),'conversion-saving'));
  if(deleted)card.append(element('p',job.originalRemoval?.status==='removed'?'Både original og konverteret kopi er slettet.':'Den konverterede kopi er slettet. Originalen er ikke slettet af denne handling.','muted'));
  if(job.error)card.append(element('p',t(job.error),'error'));
  if(mutate()&&!['complete','cancelled'].includes(job.status)){
   const cancel=btn('Annullér',async()=>{cancel.disabled=true;try{await api('conversions/'+job.id+'/cancel',{});await refresh();}catch(e){notify(e);cancel.disabled=false;}});
   cancel.disabled=!!job.cancelling;card.append(cancel);
  }
  return card;
 }
 function jobs(result){
  latestJobs=result;const rows=result.jobs||[];
  $('conversion-page-state').textContent=result.ready?'Server · NVIDIA HEVC er klar':result.reason||'Konverteringsarbejderen er ikke klar';
  const active=rows.filter(j=>['encoding','muxing','verifying','ready'].includes(j.status)),queued=rows.filter(j=>j.status==='queued').sort((a,b)=>a.queuePosition-b.queuePosition);
  const finished=rows.filter(j=>!active.includes(j)&&!queued.includes(j));
  $('conversion-work-count').textContent=active.length+queued.length;
  $('conversion-history-count').textContent=finished.length;
  let filters=$('conversion-history-filters');
  if(!filters){
   filters=element('div',undefined,'conversion-history-filters');filters.id='conversion-history-filters';filters.setAttribute('role','group');filters.setAttribute('aria-label','Vis historik efter status');
   for(const [key,label] of Object.entries(historyGroups)){
    const button=btn(label,()=>{historyFilter=key;pages['conversion-completed']=1;if(latestJobs)jobs(latestJobs);});button.dataset.historyFilter=key;button.className='conversion-status-card conversion-history-'+key;button.append(element('strong','0'),element('small',({kept:'Klar til næste trin',pending:'Følg fjernelsen',removed:'Kopien er bevaret',issues:'Kræver opmærksomhed',discarded:'Kopien er fjernet'})[key]||''));button.setAttribute('aria-controls','conversion-completed');filters.append(button);
   }
   const help=element('p','Original slettet betyder, at MediaSeed har bekræftet fjernelsen via »Fjern original«. Andre oprydninger er ikke med i denne status.','muted');
   help.className='muted conversion-history-help';$('conversion-completed').before(filters);$('conversion-completed').after(help);
  }
  let clear=$('conversion-clear-history');
  if(!clear){const tools=element('div',undefined,'conversion-history-tools'),message=element('p','Mediefilerne bevares.','muted');message.id='conversion-history-state';message.setAttribute('role','status');clear=btn('Ryd hele historikken',async()=>{clear.disabled=true;try{const result=await api('conversions/history/clear',{});await refresh();message.textContent=result.cleared+' poster fjernet fra historikken. Mediefilerne er bevaret.';}catch(e){notify(e);clear.disabled=false;}});clear.id='conversion-clear-history';tools.append(clear,message);$('conversion-completed').after(tools);}
  clear.hidden=!mutate();clear.disabled=!finished.length;

  $('conversion-summary').replaceChildren();
  for(const [caption,value] of [['Aktive',active.length],['I kø',queued.length],['Færdige i historikken',rows.filter(j=>j.status==='complete').length],['Mulig besparelse',bytes(rows.filter(j=>j.status==='complete'&&j.kind!=='mux').reduce((n,j)=>n+(j.potentialSavingBytes||0),0))]]){
   const tile=element('div',undefined,'workspace-card');tile.append(element('span',caption,'muted'),element('strong',String(value)));$('conversion-summary').append(tile);
  }
  const query=$('conversion-history-search').value.trim().toLocaleLowerCase();
  const matching=finished.filter(j=>!query||j.name.toLocaleLowerCase().includes(query));
  for(const button of filters.children){const key=button.dataset.historyFilter;const count=matching.filter(j=>key==='all'||historyGroup(j)===key).length;button.querySelector('strong').textContent=String(count);button.setAttribute('aria-label',historyGroups[key]+' · '+count);button.setAttribute('aria-pressed',String(historyFilter===key));}
  const historyRows=matching.filter(j=>historyFilter==='all'||historyGroup(j)===historyFilter);
  const historyEmpty=query?'Ingen film matcher søgningen i denne gruppe.':historyFilter==='all'?'Ingen historik endnu.':'Ingen film i gruppen »'+historyGroups[historyFilter]+'«.';
  for(const [id,list,empty] of [['conversion-active',active,'Ingen aktiv konvertering.'],['conversion-queue',queued,'Køen er tom. Vælg en anbefaling eller Konvertér video i torrentmenuen.'],['conversion-completed',historyRows,historyEmpty]])paged(id,list,jobCard,empty);
 }
 function recommendations(result){
  latestAdvice=result;const query=$('conversion-advice-search').value.trim().toLocaleLowerCase();
  const signature=JSON.stringify([result,mutate(),query]);if(signature===lastAdvice)return;lastAdvice=signature;
  const choices=(result.rows||[]).filter(r=>r.recommended),valid=new Set(choices.map(r=>r.hash+':'+r.index));
  for(const key of selected.keys())if(!valid.has(key))selected.delete(key);
  $('conversion-analyze').hidden=!mutate();$('conversion-queue-selected').hidden=!mutate();
  $('conversion-analysis-state').textContent=!result.scanned?'Start en analyse for at finde film med pladsbesparelse.':(result.total||0)+' videofiler · '+(result.pending||0)+' afventer metadata · '+choices.length+' anbefalet'+(result.errors?' · '+result.errors+' kunne ikke analyseres':'')+(result.truncated?' · begrænset til de største torrents':'');
  $('conversion-find-count').textContent=choices.length;
  const filtered=choices.filter(r=>!query||(r.title+' '+r.name).toLocaleLowerCase().includes(query));
  paged('conversion-recommendations',filtered,row=>{
   const card=element('article',undefined,'conversion-advice-row'),key=row.hash+':'+row.index;
   const label=element('label',undefined,'conversion-pick'),check=element('input');check.type='checkbox';check.checked=selected.has(key);check.disabled=!mutate();
   check.onchange=()=>{if(check.checked)selected.set(key,row);else selected.delete(key);selectionVersion++;selection();};label.append(check,element('strong',row.title));
   const info=element('div',undefined,'conversion-advice-info');
   info.append(label,element('p',bytes(row.originalBytes)+' → ca. '+bytes(row.estimatedBytes)+' · Spar ca. '+bytes(row.savingBytes),'conversion-saving'));
   const details=element('details');details.append(element('summary','Fil og estimat'),element('p',row.name,'conversion-path muted'),element('p',(row.codec?.toUpperCase()||'Video')+' → H265 · '+row.currentMbps+' Mbit/s samlet → '+row.targetMbps+' Mbit/s video'),element('p','Mulig besparelse: '+bytes(row.savingLowBytes)+'–'+bytes(row.savingHighBytes)));info.append(details);card.append(info);
   if(mutate())card.append(btn('Vælg indstillinger',()=>window.dispatchEvent(new CustomEvent('conversion-open',{detail:{hash:row.hash,indexes:[row.index],bitrate:Number($('conversion-advice-rate').value)}}))));
   return card;
  },query?'Ingen film matcher din søgning.':result.pending?'Film analyseres på serveren…':result.scanned?'Ingen film med en estimeret besparelse på mindst 15 % og 1 GiB. Prøv en lavere bitrate.':'Tryk på Find forslag for at komme i gang.');
  selection();
 }
 function selection(){const rows=[...selected.values()];$('conversion-queue-selected').disabled=!mutate()||!rows.length;$('conversion-queue-selected').textContent=rows.length?'Tilføj '+rows.length+' videoer til kø · ca. '+bytes(rows.reduce((n,r)=>n+r.savingBytes,0))+' mulig besparelse':'Tilføj valgte til kø';}
 async function refresh(){
  clearTimeout(timer);if(page.hidden||running)return;running=true;
  try{
   const version=selectionVersion,rate=$('conversion-advice-rate').value;
   const [state,rows]=await Promise.allSettled([api('conversions'),api('conversions/recommendations?bitrate='+rate)]);
   if(!page.hidden){
    if(state.status==='fulfilled')jobs(state.value);
    else $('conversion-page-state').textContent='Kunne ikke opdatere konverteringer: '+state.reason.message;
    if(version===selectionVersion&&rate===$('conversion-advice-rate').value){
     if(rows.status==='fulfilled')recommendations(rows.value);
     else {lastAdvice='';$('conversion-analysis-state').textContent='Kunne ikke hente forslag: '+rows.reason.message+' · Prøv Opdater status.';}
    }
   }
  }catch(e){$('conversion-page-state').textContent='Kunne ikke opdatere konverteringer: '+e.message;}
  finally{running=false;if(!page.hidden)timer=setTimeout(refresh,3000);}
 }
 $('conversion-refresh').onclick=refresh;
 $('conversion-advice-rate').onchange=()=>{selected.clear();selectionVersion++;lastAdvice='';selection();void refresh();};
 $('conversion-analyze').onclick=async()=>{
  const b=$('conversion-analyze');b.disabled=true;$('conversion-analysis-state').textContent='Finder færdige film…';
  try{await api('conversions/analyze',{});await refresh();}catch(e){$('conversion-analysis-state').textContent=e.message;}finally{b.disabled=false;}
 };
 $('conversion-queue-selected').onclick=async()=>{
  if(!selected.size||!mutate())return;
  try{
   const [storage,preferences,worker]=await Promise.all([api('storage'),api('conversions/preferences'),api('conversions')]);
   const dialog=element('dialog',undefined,'media-conversion-dialog');
   dialog.append(element('h2','Tilføj valgte til kø'),element('p',selected.size+' videoer · H265 · '+$('conversion-advice-rate').value+' Mbit/s. Originalerne bevares til seeding.'));
   const form=element('form'),location=element('select'),label=element('label','Gem konverterede kopier i');
   for(const row of storage.locations||[])if(row.writable)location.append(new Option(row.label,row.id));
   location.value=(storage.locations||[]).some(r=>r.id==='converted-movies'&&r.writable)?'converted-movies':storage.defaultLocation||'local';label.append(location);
   const tagLabel=element('label','Dit tag'),tag=element('input');tag.value=preferences.release_tag||'MDTech';tag.required=true;tag.maxLength=32;tag.pattern='[A-Za-z0-9][A-Za-z0-9_-]{0,31}';tagLabel.append(tag);
   const status=element('p');status.setAttribute('role','status');const submit=element('button','Tilføj til kø');submit.type='submit';submit.className='primary';
   const close=btn('Luk',()=>dialog.close());form.append(label,tagLabel);
   const options=MediaSeedConversionOptions.mount(form,preferences.options);
   if(!worker.ready||!worker.capabilities?.includes('conversion-options-v1')){submit.disabled=true;status.textContent=worker.reason||'Afventer opdatering af konverteringsworkeren. Aktuelle job bevares. Luk og åbn igen efter opdateringen.';}
   form.append(status,submit,close);dialog.append(form);document.body.append(dialog);dialog.addEventListener('close',()=>dialog.remove(),{once:true});dialog.showModal();
   let sending=false;dialog.addEventListener('cancel',event=>{if(sending)event.preventDefault();});
   form.onsubmit=async event=>{
    event.preventDefault();sending=true;submit.disabled=true;close.disabled=true;location.disabled=true;tag.disabled=true;
    const groups=new Map();for(const row of selected.values()){if(!groups.has(row.hash))groups.set(row.hash,[]);groups.get(row.hash).push(row.index);}
    const policy=options.value();form.querySelector('.conversion-options').disabled=true;
    let count=0;const failures=[];
    for(const [hash,indexes] of groups){
     try{await api('conversions',{torrent_hash:hash,indexes,bitrate:Number($('conversion-advice-rate').value),location:location.value,folder:'',release_tag:tag.value,options:policy});count+=indexes.length;for(const index of indexes)selected.delete(hash+':'+index);}
     catch(e){failures.push(e.message);}
    }
    status.textContent=count+' videoer tilføjet.'+(failures.length?' '+failures.length+' torrents kunne ikke tilføjes: '+failures.join(' · '):'');
    sending=false;close.disabled=false;location.disabled=false;tag.disabled=false;form.querySelector('.conversion-options').disabled=false;submit.textContent='Prøv resterende igen';submit.disabled=!failures.length;selection();void refresh();if(!failures.length){dialog.close();view('queue');}
   };
  }catch(e){notify(e);}
 };
 new MutationObserver(()=>{if(page.hidden)clearTimeout(timer);else void refresh();}).observe(page,{attributes:true,attributeFilter:['hidden']});
 window.addEventListener('conversion-refresh',()=>void refresh());
})();
