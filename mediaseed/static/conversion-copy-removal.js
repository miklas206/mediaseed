/* Explicit confirmation covers only this converted copy and its listed torrents. */
window.MediaSeedCopyRemoval={async open(job,refresh){
 const dialog=element('dialog',undefined,'media-conversion-dialog conversion-remove-dialog');
 dialog.setAttribute('aria-label','Slet konverteret kopi');dialog.append(element('h2','Slet konverteret kopi'));
 const status=element('p','Kontrollerer kopi, filer og torrentklient…');status.setAttribute('role','status');
 const content=element('div'),close=element('button','Luk'),update=element('button','Opdater status');
 close.type=update.type='button';close.onclick=()=>dialog.close();let sending=false,timer;
 update.hidden=true;update.onclick=()=>void poll();
 dialog.append(content,status,update,close);document.body.append(dialog);dialog.addEventListener('close',()=>{clearTimeout(timer);dialog.remove();},{once:true});dialog.addEventListener('cancel',event=>{if(sending)event.preventDefault();});dialog.showModal();
 function progress(result){
  status.textContent=result.message;update.hidden=result.status==='removed';
  if(result.status==='removed'){close.textContent='Færdig';clearTimeout(timer);void refresh();}
  else if(result.status==='pending'){status.textContent+=' '+result.remainingTorrents+' torrent(s) afventer bekræftelse. Status opdateres automatisk.';timer=setTimeout(poll,2000);}
 }
 async function poll(){
  clearTimeout(timer);if(!dialog.open)return;update.disabled=true;
  try{const result=await api('conversions/'+job.id+'/copy');if(!dialog.open)return;
   if(['pending','removed'].includes(result.status))progress(result);
   else{status.textContent='Sletningen skal gennemgås igen. Luk dialogen og åbn »Slet konverteret kopi« for at fortsætte.';update.hidden=true;}
  }catch(error){if(!dialog.open)return;status.textContent=error.message+' Status kan kontrolleres igen; der sendes ikke en ny slettekommando.';update.hidden=false;}
  finally{update.disabled=false;}
 }
 try{
  const plan=await api('conversions/'+job.id+'/copy');if(!dialog.open)return;
  if(['pending','removed'].includes(plan.status)){progress(plan);return;}
  const torrents=plan.torrents||[];
  content.append(element('h3',plan.name),element('p','Den konverterede kopi og filerne i dens mappe slettes permanent. Historikken og kildeoplysningerne bevares.'));
  if(torrents.length){
   content.append(element('p','MediaSeed stopper seeding og fjerner disse konverterede torrents fra klienten, før kopiens filer slettes:'));
   const list=element('ul');for(const torrent of torrents)list.append(element('li',torrent.name));content.append(list);
  }
  content.append(element('p',plan.originalRemoved?'Originalen er allerede slettet. Hvis du fortsætter, er ingen af de to kopier tilbage.':'Denne handling sletter ikke originalen eller ændrer dens seeding.',plan.originalRemoved?'error':'muted'));
  content.append(element('p',plan.folder,'conversion-path'),element('p',plan.fileCount+' filer · '+bytes(plan.deleteBytes)));
  const details=element('details');details.append(element('summary','Vis filer der slettes'));const list=element('ul');for(const name of plan.files)list.append(element('li',name));if(plan.fileCount>plan.files.length)list.append(element('li','… og '+(plan.fileCount-plan.files.length)+' flere filer'));details.append(list);content.append(details);
  const form=element('form'),label=element('label',undefined,'conversion-remove-confirm'),check=element('input');check.type='checkbox';check.required=true;
  const confirmation=(plan.originalRemoved?'Jeg forstår, at både originalen og den konverterede kopi vil være slettet.':'Jeg vil slette den konverterede kopi og filerne i dens mappe permanent.')+(torrents.length?' Jeg vil også stoppe dens seeding og har kontrolleret trackerens seedkrav.':'');
  label.append(check,element('span',confirmation));
  const submit=element('button',plan.resuming?'Fortsæt sletning':torrents.length?'Stop seeding og slet kopi':'Slet kopi og filer');submit.type='submit';submit.className='danger';submit.disabled=true;check.onchange=()=>{submit.disabled=!check.checked;};form.append(label,submit);content.append(form);
  status.textContent=plan.resuming?'Et tidligere forsøg blev afbrudt. Gennemgå de resterende filer før du fortsætter.':'Sletningen kan ikke fortrydes.';
  form.onsubmit=async event=>{event.preventDefault();if(!check.checked||sending)return;sending=true;submit.disabled=true;check.disabled=true;close.disabled=true;status.textContent=torrents.length?'Stopper kopiens seeding og afventer torrentklienten…':'Sletter den konverterede kopi…';
   try{const result=await api('conversions/'+job.id+'/copy/remove',{confirmed:true,confirmation:plan.confirmation});form.remove();progress(result);void refresh();}
   catch(error){status.textContent=error.message+' Kontrollér status før et nyt forsøg.';form.remove();update.hidden=false;void refresh();}
   finally{sending=false;close.disabled=false;}
  };
 }catch(error){status.textContent=error.message;}
}};
