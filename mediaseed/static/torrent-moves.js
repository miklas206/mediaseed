/* Selection and durable, verified file moves; supports list and card layouts. */
(() => {
  const selected = new Set(), notified = new Set();
  const phases = {queued:['Queued','I kø'],hashing:['Checking source files','Kontrollerer kildefiler'],moving:['Moving files','Flytter filer'],verifying:['Checking destination files','Kontrollerer filer i målmappen'],complete:['Moved and verified','Flyttet og kontrolleret'],needs_attention:['Move needs attention','Flytning kræver kontrol']};
  const text = (en, da) => locale().startsWith('da') ? da : en;
  const phase = value => text(...(phases[value] || phases.queued));
  const button = (en, da, action) => {const node=command(text(en,da), action);node.type='button';return node;};
  let toolbar, selectButton, selectLabel, activity, latest, dialog, polling=false, nextPoll=0;
  function compactAction(button, path) {
    const label = element('span', button.textContent, 'torrent-action-label');
    const icon = document.createElementNS('http://www.w3.org/2000/svg','svg');
    icon.setAttribute('viewBox','0 0 24 24');
    icon.setAttribute('aria-hidden','true');
    const line = document.createElementNS(icon.namespaceURI,'path');
    line.setAttribute('d',path);
    icon.append(line);
    button.replaceChildren(icon,label);
    return label;
  }
  let panel, panelBody, panelSignature='', panelMode='move', jobView=null, removing=false;
  const stacked = matchMedia('(max-width:1100px)');
  let expanded = false;
  function setExpanded(showActions) {
    expanded = showActions;
    const collapsed = stacked.matches && !showActions;
    panel.classList.toggle('selection-collapsed', collapsed);
    const toggle = panel.querySelector('.selection-toggle');
    toggle.hidden = !stacked.matches;
    toggle.setAttribute('aria-expanded', String(!collapsed));
    setText(toggle, collapsed ? text('Actions','Handlinger') : text('Hide','Skjul'));
    const summary = panel.querySelector('.selection-count');
    if (summary.dataset.total) setText(summary, collapsed ? selectionCount() : summary.dataset.total);
    panelBody.hidden = collapsed;
    // Load folders only when requested. A multi-selection can change many times.
    if (!collapsed && panelBody.dataset.pending === 'true') {
      delete panelBody.dataset.pending;
      void openMoveForm(chosen(), panelBody);
    }
  }
  stacked.addEventListener('change', () => {
    if (panel && !panel.hidden) setExpanded(expanded || panelBody.contains(document.activeElement));
  });
  const downloads=document.querySelector('#downloads');
  const setText=(node,value)=>{if(node.textContent!==value)node.textContent=value;};


  // Keep simultaneous removal and move counts together in the existing toast.
  const operationProgress = new Map();
  function progressNotice(key, label, active, failed = false) {
    const previous = operationProgress.get(key);
    if (previous?.label === label && previous.active === active && previous.failed === failed) return;
    if (active && !previous?.active) {
      for (const [id, entry] of operationProgress) if (!entry.active) operationProgress.delete(id);
    }
    operationProgress.set(key, {label, active, failed});
    const entries = [...operationProgress.values()], busy = entries.some(entry => entry.active);
    showNotification(entries.map(entry => entry.label).join(' · '), entries.some(entry => entry.failed) ? 'danger' : busy ? 'info' : 'success', busy);
  }
  function moveNotice(job, unavailable = false) {
    const done = job.items.filter(row => row.phase === 'complete').length, total = job.items.length;
    const active = !['complete','needs_attention'].includes(job.status);
    let label = text(`Moving: ${done} of ${total} complete`, `Flytter: ${done} af ${total} færdige`);
    if (job.status === 'complete') label = text(`Moved: ${done} of ${total} complete`, `Flyttet: ${done} af ${total} færdige`);
    if (job.status === 'needs_attention') label += text(' · needs review', ' · kræver kontrol');
    if (unavailable) label += text(' · waiting for updated status', ' · afventer opdateret status');
    progressNotice('move', label, active, job.status === 'needs_attention' || unavailable);
  }

  function rowFor(hash) {return torrents.find(row=>row.hash===hash);}
  function eligible(row) {return row?.progress===1 && ['uploading','stalledUP','forcedUP','stoppedUP','pausedUP','queuedUP'].includes(row.state);}
  function chosen() {return [...selected].map(rowFor).filter(Boolean);}
  function clearSelection() {
    if (removing) return;
    const restore = panel.contains(document.activeElement);
    const first = downloads.querySelector('.torrent-move-select input:checked');
    selected.clear();jobView=null;panelSignature='';sync();
    if (restore) (first || selectButton).focus({preventScroll:true});
  }
  function choose(rows) {if(removing)return;selected.clear();for(const row of rows)selected.add(row.hash);panelMode='move';jobView=null;panelSignature='';expanded=true;sync();}
  function sync() {
    const heading=downloads?.querySelector('.downloads-heading .actions');
    if (!heading || typeof appRole==='undefined') return;
    if (!toolbar) {
      downloads.classList.add('torrent-actions-ready');
      if(!globalThis.MediaSeedList)downloads.classList.add('torrent-legacy-layout');
      const grid=downloads.querySelector('.seed-download-grid');
      panel=element('aside',undefined,'torrent-action-panel');panel.id='torrent-action-panel';panel.hidden=true;
      panel.setAttribute('aria-label',text('Selected torrents','Valgte torrents'));grid.append(panel);
      // Keep selection controls from covering the next row reached with Tab.
      grid.addEventListener('focusin', event => {
        if (stacked.matches && expanded && !panel.hidden && !panel.contains(event.target)) setExpanded(false);
      });
      panel.addEventListener('keydown', event => {
        if (event.key === 'Escape' && stacked.matches && expanded) {
          event.preventDefault();
          setExpanded(false);
          panel.querySelector('.selection-toggle').focus({preventScroll:true});
        }
      });
      // Keep title/add above the panel; search/view above a separate filter row.
      const titlebar=element('div',undefined,'torrent-titlebar');
      const title=downloads.querySelector('.downloads-heading h2'),add=document.querySelector('#new-torrent');
      downloads.querySelector('.downloads-heading').before(titlebar);titlebar.append(title,add);
      new MutationObserver(()=>{if(add.parentElement!==titlebar)titlebar.append(add);}).observe(heading,{childList:true});
      const filters=downloads.querySelector('.download-filters'),filterbar=filters.querySelector('.toolbar');
      const search=document.querySelector('#search').closest('label');search.classList.add('torrent-search');
      const topbar=downloads.querySelector('.downloads-heading');topbar.prepend(search);
      if(filterbar)for(const child of [...filterbar.children])child.classList.add('torrent-filter-field');
      grid.querySelector('.seed-torrent-panel').prepend(topbar,filters);
      toolbar=element('div',undefined,'torrent-move-toolbar');toolbar.id='torrent-move-toolbar';
      selectButton=button('Select visible','Vælg viste',()=>{
        if(removing)return;
        const rows=[...document.querySelectorAll('#torrents [data-hash]')].map(node=>rowFor(node.dataset.hash)).filter(Boolean);
        const clear=rows.every(row=>selected.has(row.hash));for(const row of rows)clear?selected.delete(row.hash):selected.add(row.hash);
        jobView=null;expanded=false;sync();
      });
      activity=button('Move history','Flyttehistorik',()=>latest?show(latest):null);activity.className='torrent-move-history';
      activity.title=text('Move history','Flyttehistorik');activity.hidden=true;
      compactAction(activity,'M3 11a9 9 0 1 1 2.5 7.3M3 5v6h6M12 7v5l3 2');
      selectLabel=compactAction(selectButton,'M3 6l1.5 1.5L8 4M3 13l1.5 1.5L8 11M3 20l1.5 1.5L8 18M12 6h9M12 13h9M12 20h9');
      toolbar.append(activity,selectButton);heading.append(toolbar);
    }
    toolbar.hidden=appRole==='viewer';
    for(const hash of selected)if(!rowFor(hash) || pendingRemovals.has(hash))selected.delete(hash);
    const visible=[...document.querySelectorAll('#torrents [data-hash]')];
    const all=visible.length>0 && visible.every(item=>selected.has(item.dataset.hash));
    setText(selectLabel,all?text('Clear visible','Fravælg viste'):text('Select visible','Vælg viste'));
    selectButton.title=selectLabel.textContent;
    selectButton.dataset.selected=String(all);
    selectButton.disabled=removing || !visible.length;
    for(const item of visible) {
      const row=rowFor(item.dataset.hash);if(!row)continue;
      let box=item.querySelector('.torrent-move-select input');
      if(!box) {
        const label=element('label',undefined,'torrent-move-select');box=element('input');box.type='checkbox';
        box.addEventListener('change',()=>{box.checked?selected.add(row.hash):selected.delete(row.hash);jobView=null;expanded=false;sync();});
        label.append(box);item.append(label);
      }
      box.checked=selected.has(row.hash);box.disabled=removing;box.closest('label').hidden=appRole==='viewer';
      item.classList.toggle('torrent-is-selected',box.checked);
      box.setAttribute('aria-label',text('Select torrent: ','Vælg torrent: ')+row.name);
      const menu=item.querySelector('.torrent-menu-content');
      if(menu && !menu.querySelector('[data-move-torrent]') && appRole!=='viewer') {
        const move=button('Move files…','Flyt filer…',()=>{item.querySelector('.torrent-menu').open=false;choose([rowFor(row.hash)]);});
        move.dataset.moveTorrent=row.hash;move.disabled=!eligible(row);move.className='torrent-menu-choice';
        move.title=text('Move completed files and verify their contents','Flyt færdige filer og kontrollér indholdet');menu.prepend(move);
      }
    }
    syncPanel();
  }

  const selectionCount = () => text(selected.size + ' selected', selected.size + (selected.size === 1 ? ' valgt' : ' valgte'));
  function panelShell(title) {
    if(panelBody)panelBody.open=false;
    panel.replaceChildren();panel.hidden=false;downloads.classList.add('torrent-panel-open');
    const header=element('div',undefined,'torrent-action-heading'),heading=element('h3',title);
    const caption = element('span', title, 'selection-title');
    const summary = element('span', jobView || removing ? title : selectionCount(), 'selection-count');
    summary.setAttribute('role','status');
    heading.replaceChildren(caption,summary);
    const toggle = element('button');
    toggle.type='button';
    toggle.onclick=() => setExpanded(!expanded);
    toggle.className='selection-toggle';
    toggle.setAttribute('aria-controls','torrent-action-fields');
    const close = button('Close','Luk',clearSelection);
    close.disabled = removing;
    if (!jobView) close.title = text('Clear selection','Ryd valg');
    header.append(heading,toggle,close);panel.append(header);
    panelBody=element('div',undefined,'torrent-action-body');
    panelBody.id='torrent-action-fields';
    panelBody.open=true;
    panel.append(panelBody);
    setExpanded(expanded);
    return panelBody;
  }
  function syncPanel() {
    if(!panel || removing)return;
    if(appRole==='viewer' || (!selected.size && !jobView)) {
      if(panelBody)panelBody.open=false;
      expanded=false;panel.hidden=true;downloads.classList.remove('torrent-panel-open');panelSignature='';return;
    }
    const rows=chosen(),signature=JSON.stringify([rows.map(row=>[row.hash,row.name,eligible(row)]),panelMode,locale(),jobView?.id]);
    if(panelSignature===signature || removing)return;
    panelSignature=signature;
    if(jobView){const node=panelShell(text('File move','Filflytning'));node.dataset.job=jobView.id;paint(node,jobView);return;}
    const node=panelShell(text('Selected torrents','Valgte torrents'));
    const summary = element('p', selectionCount() + ' · ' + bytes(rows.reduce((sum,row)=>sum+Number(row.size||0),0)), 'torrent-selection-summary');
    const names=element('ul',undefined,'torrent-move-names');for(const row of rows){const item=element('li'),name=element('span',row.name);name.title=row.name;item.append(name);names.append(item);}
    panel.querySelector('.selection-count').dataset.total = summary.textContent;
    node.append(summary,names);
    setExpanded(expanded);
    const tabs=element('div',undefined,'torrent-action-tabs');tabs.setAttribute('role','group');tabs.setAttribute('aria-label',text('Action for selected torrents','Handling for valgte torrents'));
    for(const [mode,en,da] of [['move','Move','Flyt'],['remove','Remove / delete','Fjern / slet']]) {
      const tab=button(en,da,()=>{
        if (panelMode===mode) return;
        panelMode=mode;syncPanel();
        panel.querySelector('.torrent-action-tabs [aria-pressed=true]').focus({preventScroll:true});
      });tab.setAttribute('aria-pressed',String(panelMode===mode));tabs.append(tab);
    }
    node.append(tabs);
    if(panelMode==='move') {
      if(rows.some(row=>!eligible(row)))node.append(element('p',text('Moving requires completed torrents. You can still remove or delete this selection.','Flytning kræver færdige torrents. Du kan stadig fjerne eller slette de valgte.'),'muted'));
      else if (node.hidden) node.dataset.pending='true';
      else void openMoveForm(rows,node);
    }else removalChoices(node,rows);
  }

  function removalChoices(node,rows) {
    node.append(element('p',text('Choose whether downloaded files should be kept.','Vælg, om de downloadede filer skal bevares.'),'muted'));
    const keep=button('Remove torrents · keep files','Fjern torrents · behold filer',()=>confirmBatchRemoval(rows,false));keep.className='torrent-remove-keep';
    const files=button('Delete torrents and files…','Slet torrents og filer…',()=>confirmBatchRemoval(rows,true));files.className='danger torrent-remove-files';
    node.append(keep,element('small',text('Stops seeding and removes the torrents. Your files remain in their folders.','Stopper seeding og fjerner torrents. Filerne bliver i deres mapper.'),'muted'),files,element('small',text('Deletes downloaded files as well. This cannot be undone.','Sletter også de downloadede filer. Det kan ikke fortrydes.'),'muted'));
  }
  function confirmBatchRemoval(rows,deleteFiles) {
    if(removing || appRole==='viewer')return;
    const snapshot=rows.map(row=>({...row}));
    const node=shell(deleteFiles?text('Delete torrents and files?','Slet torrents og filer?'):text('Remove torrents?','Fjern torrents?'));
    node.append(element('p',text(`${snapshot.length} selected torrents`,`${snapshot.length} valgte torrents`)));
    const names=element('ul',undefined,'torrent-move-names');for(const row of snapshot)names.append(element('li',row.name));node.append(names);
    const warning=element('p',deleteFiles?text('All downloaded files belonging to these torrents will be deleted. This cannot be undone.','Alle downloadede filer, der tilhører disse torrents, bliver slettet. Det kan ikke fortrydes.'):text('The torrents are removed and seeding stops. Downloaded files remain in their current folders.','Torrents fjernes, og seeding stopper. Downloadede filer bliver i deres nuværende mapper.'));node.append(warning);
    node.append(element('p',text('This also removes torrents that have not reached their selected seeding ratio or 50 hours of seeding. Are you sure you want to remove all torrents listed above?','Dette fjerner også torrents, som ikke har nået deres valgte seedingratio eller 50 timers seeding. Er du sikker på, at du vil fjerne alle torrents på listen ovenfor?'),'muted'));
    const form=element('form');let consent;
    if(deleteFiles) {const label=element('label',undefined,'torrent-delete-consent');consent=element('input');consent.type='checkbox';consent.required=true;label.append(consent,element('span',text('I understand that the downloaded files will be permanently deleted.','Jeg forstår, at de downloadede filer slettes permanent.')));form.append(label);}
    const actions=element('div',undefined,'actions');
    const cancel=button('Cancel','Annuller',()=>node.close());
    const submit=element('button',deleteFiles?text('Delete torrents and files','Slet torrents og filer'):text('Remove torrents · keep files','Fjern torrents · behold filer'),deleteFiles?'danger':'primary');submit.type='submit';
    if(consent){submit.disabled=true;consent.onchange=()=>{submit.disabled=!consent.checked;};}
    actions.append(cancel,submit);form.append(actions);node.append(form);
    form.onsubmit=async event=>{
      event.preventDefault();if(removing || (deleteFiles && !consent.checked))return;
      removing=true;node.close();sync();
      const target=panelShell(text('Removing selected torrents','Fjerner valgte torrents'));
      const status=element('p',undefined,'torrent-removal-status');status.setAttribute('role','status');target.append(status);
      const results=element('ul',undefined,'torrent-removal-results');target.append(results);
      let completed=0,failed=0,settled=0;
      const confirmations=[];
      function updateProgress() {
        const active=settled<snapshot.length;
        let label=active?text(`Removing: ${completed} of ${snapshot.length} complete`,`Fjerner: ${completed} af ${snapshot.length} færdige`):text(`Removed: ${completed} of ${snapshot.length} complete`,`Fjernet: ${completed} af ${snapshot.length} færdige`);
        if(failed)label+=text(` · ${failed} not confirmed; see details`, ` · ${failed} ikke bekræftet; se detaljer`);
        status.textContent=label;progressNotice('remove',label,active,failed>0);
      }
      function failure(row,error) {
        failed++;selected.add(row.hash);
        results.append(element('li',row.name+' · '+error.message));
      }
      updateProgress();
      for(const row of snapshot) {
        try {
          // Count completion only after the client confirms disappearance.
          await torrentAction(row,'remove',deleteFiles,true);
          selected.delete(row.hash);
          confirmations.push(confirmRemoval(row,{silent:true}).then(()=>{completed++;},error=>failure(row,error)).finally(()=>{settled++;updateProgress();}));
        }catch(error){failure(row,error);settled++;updateProgress();}
      }
      await Promise.all(confirmations);
      removing=false;panelSignature='';sync();
      if(selected.size)panelBody.append(element('p',status.textContent,'muted'),results);

    };
    cancel.focus();
  }

  function shell(title) {
    if(dialog?.open)dialog.close();
    dialog=element('dialog',undefined,'torrent-move-dialog');dialog.id='torrent-move-dialog';
    const heading=element('h2',title);heading.id='torrent-move-title';dialog.setAttribute('aria-labelledby',heading.id);
    const header=element('div',undefined,'heading');header.append(heading,button('Close','Luk',()=>dialog.close()));dialog.append(header);
    const node=dialog;node.addEventListener('close',()=>{node.remove();if(dialog===node)dialog=null;},{once:true});
    document.body.append(node);node.showModal();return node;
  }

  async function openMoveForm(rows, node) {
    if(appRole==='viewer' || !rows.length || rows.some(row=>!eligible(row)))return;
    node.append(element('p',text('Files are moved and their contents verified. Seeding and pause status are preserved. Existing destination files are never overwritten.','Filerne flyttes, og indholdet kontrolleres bagefter. Seeding og pausestatus bevares. Eksisterende filer i målmappen overskrives aldrig.'),'muted'));
    const status=element('p',text('Loading folders…','Henter mapper…'),'muted');status.setAttribute('role','status');node.append(status);
    try {
      const storage=await api('storage');if(!node.open)return;
      const form=element('form'),label=element('label',text('Destination','Målmappe')),location=element('select');
      for(const row of storage.locations || []) {const option=new Option(row.label,row.id);option.disabled=!row.available || !row.writable;location.append(option);}
      location.value=(storage.locations || []).find(row=>row.available && row.writable && row.id==='movies')?.id || (storage.locations || []).find(row=>row.available && row.writable)?.id || '';
      location.setAttribute('aria-label',text('Storage location','Lagerplacering'));label.append(location);form.append(label);
      const path=element('p',undefined,'torrent-move-path'),folders=element('select'),up=button('Parent folder','Overordnet mappe',()=>void browse(folder.split('/').slice(0,-1).join('/')).catch(notify));
      folders.setAttribute('aria-label',text('Subfolder','Undermappe'));form.append(path,folders,up);
      const submit=element('button',text('Move and verify','Flyt og kontrollér'),'primary');submit.type='submit';form.append(submit);node.append(form);
      let folder='',ready=false,generation=0;
      async function browse(value) {
        ready=false;submit.disabled=true;folders.disabled=true;const request=++generation;
        const result=await api(`storage/folders?location=${encodeURIComponent(location.value)}&folder=${encodeURIComponent(value)}`);
        if(request!==generation || !node.open)return;
        folder=value;path.textContent=location.selectedOptions[0].textContent+' /'+value;up.disabled=!value;
        folders.replaceChildren(new Option(text('Use this folder','Brug denne mappe'),''),...result.folders.map(row=>new Option(row.name,row.name)));
        ready=result.writable;submit.disabled=!ready;folders.disabled=false;status.textContent='';
      }
      location.onchange=()=>void browse('').catch(notify);
      folders.onchange=()=>{if(folders.value)void browse([folder,folders.value].filter(Boolean).join('/')).catch(notify);};
      form.onsubmit=async event=>{
        event.preventDefault();if(!ready)return;submit.disabled=true;
        try {const job=await api('torrent-moves',{hashes:rows.map(row=>row.hash),location:location.value,folder},'POST');latest=job;nextPoll=0;moveNotice(job);show(job);void poll();}
        catch(error){notify(error);submit.disabled=false;}
      };
      await browse('');
    } catch(error) {status.textContent=text('Folders could not be loaded. Close this window and try again.','Mapperne kunne ikke hentes. Luk vinduet, og prøv igen.');notify(error);}
  }

  function paint(node, job) {
    let target=node.querySelector('.torrent-move-progress');
    if(!target){target=element('div',undefined,'torrent-move-progress');target.setAttribute('role','status');target.setAttribute('aria-live','polite');node.append(target);}
    target.replaceChildren(element('strong',phase(job.status)));
    for(const row of job.items) {
      const block=element('section'),name=element('p',row.name),label=element('small',phase(row.phase));
      block.append(name,label);
      if(['hashing','verifying','complete'].includes(row.phase)) {
        const progress=element('progress');progress.max=row.bytes || 1;progress.value=row.phase==='complete'?(row.bytes || 1):Math.min(row.bytes,row.checkedBytes || 0);
        progress.setAttribute('aria-label',phase(row.phase)+': '+row.name);block.append(progress);
      }
      if(row.phase==='complete')block.append(element('small',text(`${row.verifiedFiles} files verified`,`${row.verifiedFiles} filer kontrolleret`)));
      target.append(block);
    }
    if(job.error){target.append(element('p',text('The move needs review. Files have been preserved.','Flytningen kræver kontrol. Filerne er bevaret.'),'muted'),element('p',job.error));target.append(button('Try again','Prøv igen',async()=>{try{latest=await api(`torrent-moves/${job.id}/retry`,{},'POST');nextPoll=0;moveNotice(latest);paint(node,latest);void poll();}catch(error){notify(error);}}));}
    if(job.status!=='complete')target.append(element('p',text('You can close the panel. The job continues in the background.','Du kan lukke panelet. Arbejdet fortsætter i baggrunden.'),'muted'));
  }
  function show(job) {jobView=job;panelSignature='';expanded=true;syncPanel();}
  async function poll() {
    if(polling || !csrf || Date.now()<nextPoll)return;
    polling=true;
    try {
      const jobs=await api('torrent-moves');if(!Array.isArray(jobs))return;
      const job=jobs[0];if(!job)return;const wasActive=latest?.id===job.id && latest.status!=='complete';latest=job;
      sync();activity.hidden=false;activity.title=text('Move history','Flyttehistorik')+': '+phase(job.status);
      if(panelBody?.dataset.job===job.id){jobView=job;paint(panelBody,job);}
      if(!['complete','needs_attention'].includes(job.status) || wasActive)moveNotice(job);
      if(job.status==='complete' && wasActive && !notified.has(job.id)) {
        notified.add(job.id);for(const row of job.items)selected.delete(row.hash);sync();
        if(typeof seedDetailCache!=='undefined')seedDetailCache.clear();
      }
    } catch(error) {if(latest && !['complete','needs_attention'].includes(latest.status))moveNotice(latest,true);else if(panelBody?.dataset.job)notify(error);}
    finally {polling=false;nextPoll=Date.now()+(latest && !['complete','needs_attention'].includes(latest.status)?1500:15000);}
  }
  const list=document.querySelector('#torrents');if(!list)return;
  new MutationObserver(sync).observe(list,{childList:true,subtree:true});sync();
  new MutationObserver(sync).observe(document.documentElement,{attributes:true,attributeFilter:['lang']});
  setInterval(()=>void poll(),1500);
})();
