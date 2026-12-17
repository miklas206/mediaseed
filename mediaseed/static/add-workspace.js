/* Aligned source/estimate and destination/seeding rows; existing handlers remain. */
(() => {
  const form=document.querySelector('#add-torrent-form'),modal=document.querySelector('#add-torrent');if(!form||!modal)return;
  const source=document.createElement('section');source.className='add-source-column';
  const settings=document.createElement('section');settings.className='add-settings-column';
  const preview=document.querySelector('#seed-add-preview'),previewButton=document.querySelector('#seed-preview-button');
  for(const selector of ['.input-mode','#magnet-field','#file-field','#torrent-file-selection'])source.append(form.querySelector(selector));
  const location=form.querySelector('.download-location'),cleanup=form.querySelector('.cleanup-settings'),ratio=form.querySelector('[name="ratio"]').closest('label');
  const summary=document.createElement('aside');summary.className='add-ratio-summary';const caption=document.createElement('h3');caption.textContent=t('Account ratio after adding');summary.append(caption,preview,previewButton);ratio.hidden=true;ratio.querySelector("input").disabled=true;form.append(ratio);
  const storageStatus=element('p','','muted');storageStatus.id='add-storage-status';storageStatus.setAttribute('role','status');
  const storageRetry=element('button',t('Reload folders'));storageRetry.type='button';storageRetry.id='add-storage-retry';storageRetry.hidden=true;storageRetry.onclick=()=>{void retryAddStorage().catch(notify);};
  settings.append(cleanup);
  const help=document.createElement('details'),helpTitle=document.createElement('summary');helpTitle.textContent=t('Folder help');help.className='add-folder-help';for(const p of [...location.querySelectorAll('p')].slice(1))help.append(p);help.prepend(helpTitle);location.append(help,storageStatus,storageRetry);
  const actions=form.querySelector(':scope > .actions');actions.classList.add('add-submit-actions');
  const hints=document.createElement('details'),hintsTitle=document.createElement('summary');hints.className='add-seeding-notes';hintsTitle.textContent=t('Seeding and VPN');hints.append(hintsTitle,document.querySelector('#add-seeding-help'),document.querySelector('#add-start-help'));settings.append(hints);
  form.prepend(source,summary,location,settings);form.append(actions);
  const duplicateName=document.querySelector('#file-name');duplicateName.hidden=true;
  for(const p of document.querySelectorAll('#torrent-file-selection > p.muted'))p.hidden=true;
  previewButton.textContent=t('Refresh estimate');
  let timer,last='';
  function changed(){clearTimeout(timer);timer=setTimeout(()=>{if(!modal.open)return;const fileMode=form.elements.namedItem('mode').value==='file',files=torrentFiles.filter(item=>item.state!=='added');const signature=fileMode?files.map(item=>torrentFileKey(item.file)).join('|'):document.querySelector('#add-magnet').value;
    if(!signature){last='';preview.replaceChildren(element('p',t('Choose files or paste a magnet to see the estimated account ratio.'),'muted'));return;}
    if(signature===last)return;last=signature;richPreview.retries=0;void richPreview();
  },250);}
  function labels(){caption.textContent=t('Account ratio after adding');previewButton.textContent=t('Refresh estimate');helpTitle.textContent=t('Folder help');hintsTitle.textContent=t('Seeding and VPN');storageRetry.textContent=t('Reload folders');renderAddStorageStatus();}
  new MutationObserver(labels).observe(document.documentElement,{attributes:true,attributeFilter:['lang']});labels();
  modal.addEventListener('close',()=>{last='';clearTimeout(timer);});
  new MutationObserver(changed).observe(document.querySelector('#torrent-file-list'),{childList:true,subtree:true});
  globalThis.MediaSeedAdd={changed,showFolderStep:()=>addWizard.show(0)};
  const addWizard=MediaWizard({form,dialog:modal,titles:['Torrent and folder','Ratio, seeding and files'],groups:[[source,location],[summary,settings]],onStep:step=>{if(step===1)changed();},validate:step=>{
    if(step===0 && globalThis.MediaLibrary?.valid(addLocation.value,addFolderPath)===false)return false;
    if(step===0 && !addStorageReady){globalThis.MediaSeedAdd.showFolderStep();notify(new Error(addStorageProblem()));return false;}
    if(step===0 && form.elements.namedItem('mode').value==='file' && !torrentFiles.some(item=>item.state!=='added')) {notify(new Error(t('Choose a torrent file')));return false;}
    return true;
  }});
  modal.querySelector('#add-title').after(form.querySelector('.wizard-progress'));
  const feed=document.querySelector('#feed-form'), feedDialog=document.querySelector('#feeds-editor');
  const feedRatioInput=feed.elements.namedItem('ratio');feedRatioInput.disabled=true;
  const feedRatio=feedRatioInput.closest('label');feedRatio.hidden=true;
  const cleanupCopy=cleanup.cloneNode(true);
  for(const node of cleanupCopy.querySelectorAll('[id]'))node.id=node.id.replace('add-','feed-');
  const policy=()=>({mode:document.querySelector('#feed-cleanup-mode').value,hours:Number(document.querySelector('#feed-cleanup-hours').value||50),ratio:Number(document.querySelector('#feed-cleanup-ratio').value||1),delete_files:document.querySelector('#feed-cleanup-action').value==='files'});
  const updatePolicy=()=>{const value=policy(),active=value.mode!=='never';document.querySelector('#feed-cleanup-options').hidden=!active;
    for(const [key,visible] of [['hours',['time','both','either'].includes(value.mode)],['ratio',['ratio','both','either'].includes(value.mode)]]) {document.querySelector('#feed-cleanup-'+key+'-field').hidden=!visible;document.querySelector('#feed-cleanup-'+key).disabled=!visible;}
    document.querySelector('#feed-cleanup-action').disabled=!active;document.querySelector('#feed-cleanup-warning').hidden=!active||!value.delete_files;
  };
  const feedHelp=element('p',t('Seeding rules apply to new downloads from this feed. Existing torrents keep their settings.'),'muted');
  const first=[...feed.children].filter(node=>node!==feedRatio&&!node.classList.contains('actions'));
  MediaWizard({form:feed,dialog:feedDialog,titles:['Feed and folder','Seeding and files'],groups:[first,[cleanupCopy,feedHelp]]});
  cleanupCopy.onchange=updatePolicy;
  globalThis.MediaSeedFeedPolicy={value:policy,load:value=>{value=value||{};for(const [key,defaultValue] of [['mode','never'],['hours',50],['ratio',1],['action','torrent']])document.querySelector('#feed-cleanup-'+key).value=key==='action'?(value.delete_files?'files':'torrent'):(value[key]??defaultValue);updatePolicy();}};
  feed.addEventListener('reset',()=>MediaSeedFeedPolicy.load()); updatePolicy();
})();
