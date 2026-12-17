/* Per-torrent review. All source URLs and identity checks stay on the server. */
(() => {
  const panel = element('dialog'), title = element('h2'), header = element('header');
  const content = element('div',undefined,'recovery-content');
  const dismiss = command('', () => panel.close());
  panel.id = 'recovery-sheet';
  title.id = 'recovery-title';
  panel.setAttribute('aria-labelledby',title.id);
  header.append(title,dismiss);
  panel.append(header,content);
  document.body.append(panel);
  const admin = () => appRole === 'administrator';
  const actions = document.querySelector('.seed-list-option-fields');
  const preferences = command('', () => {
    actions.closest('details').open = false;
    return settings();
  });
  preferences.id = 'recovery-settings';
  actions?.append(preferences);
  const stage = {
    excluded:'Automatic help off for this download', pieces:'Checking verified pieces…', search:'Finding matching sources…', preparing:'Preparing a separate copy…',
    active:'Extra source active', verified:'Pieces received', queued:'Waiting for a queue slot',
    waiting:'Waiting for matching pieces', stopped:'Extra source stopped', stopping:'Stopping extra source…',
    complete:'Original complete', changed:'The source changed', paused:'Help paused', interrupted:'Help interrupted',
    permission:'Permission expired', transport:'Local transfer unavailable', starting:'Starting extra source…',
    peers:'Peers offered to the client', none:'No matching source yet', unavailable:'Could not verify the source',
    idle:'Stopped after 30 minutes without a new piece', helper:'Extra copy', observing:'Watching progress',
  };
  const caption = value => t(stage[value?.status] || 'Extra sources');
  const text = (value, css='muted') => element('p',value,css);
  const group = () => element('div',undefined,'recovery-actions');
  let generation = 0, timer, token, restore, saving = false;
  function refreshControls() {
    preferences.textContent = t('Extra sources');
    preferences.hidden = !admin();
  }
  function next() {
    generation++;
    clearTimeout(timer);
    const previous = token;
    token = null;
    if (previous && !saving) void api('recovery/review/' + previous + '/cancel',{}).catch(()=>{});
    return generation;
  }
  panel.addEventListener('cancel',e => { if (saving) e.preventDefault(); });
  panel.addEventListener('close',() => {
    if (panel.open) return;
    next();
    const item = [...document.querySelectorAll('#torrents [data-hash]')].find(x => x.dataset.hash === restore);
    if (item) item.querySelector('.torrent-menu summary')?.focus({preventScroll:true});
    else if (restore === 'settings') document.querySelector('.seed-list-options summary')?.focus({preventScroll:true});
  });
  function screen(key, from) {
    const current = next();
    restore = from;
    title.textContent = t(key);
    dismiss.textContent = t('Close');
    content.replaceChildren();
    if (!panel.open) panel.showModal();
    content.scrollTop = 0;
    return current;
  }
  function failure(error) {
    const notice = text(t(error.message || 'The source search did not finish. Try again.'),'recovery-error');
    notice.setAttribute('role','alert');
    content.querySelector('.recovery-error')?.remove();
    content.prepend(notice);
    content.scrollTop = 0;
  }
  function busy(value) {
    saving = value;
    dismiss.disabled = value;
    content.inert = value;
    panel.setAttribute('aria-busy',String(value));
  }
  function flag(key, checked, textKey, description) {
    const label = element('label',undefined,'recovery-flag'), control = element('input');
    const words = element('span');
    control.type = 'checkbox';
    control.name = key;
    control.checked = checked;
    words.append(element('strong',textKey));
    if (description) words.append(element('small',t(description)));
    label.append(control,words);
    content.append(label);
    return control;
  }
  async function settings(from) {
    if (!admin()) return;
    const current = screen('Extra sources',typeof from === 'string' ? from : 'settings');
    content.append(text(t('Loading…')));
    try {
      const cfg = await api('recovery/settings');
      if (current !== generation || !panel.open) return;
      content.replaceChildren();
      const auto = flag('automatic',cfg.automatic,t('Help stalled downloads automatically'),
        'After 15 minutes without progress, check local copies and public peers first. One extra download at a time.');
      content.append(text(t('A new source may need space for a full copy. Stopping help keeps files on disk.')));
      content.append(element('h3',t('Allowed trackers')));
      content.append(text(t('Local transfers can count as downloads on private trackers and affect your ratio.')));
      const trackers = cfg.accounts.map(account => flag('site',cfg.trackers.includes(account.id),account.name));
      if (!trackers.length) content.append(text(t('Add an account under Trackers to search private sources.')));
      const free = flag('onlyFree',cfg.onlyFree,t('Require 100% freeleech for new tracker downloads'),
        'A temporary discount can end. Seeding rules still apply.');
      const share = flag('sharePrivate',cfg.sharePrivate,t('Search public sites for private titles'),
        'This sends the title to enabled public plugins. Private links and passkeys stay private.');
      function changed() {
        const none = !trackers.some(x => x.checked);
        share.disabled = none;
        free.disabled = none;
        if (none) share.checked = false;
      }
      trackers.forEach(x => x.onchange=changed);
      changed();
      const save = command(t('Save'),async () => {
        busy(true);
        try {
          await api('recovery/settings',{automatic:auto.checked,onlyFree:free.checked,sharePrivate:share.checked,
            trackers:cfg.accounts.filter((a,i)=>trackers[i].checked).map(a=>a.id)},'PUT');
          panel.close();
          showNotification(t('Extra source settings saved.'),'success');
          void refresh();
        } catch(error) { failure(error); }
        finally { busy(false); }
      });
      save.className = 'primary';
      const bar = group();
      bar.append(save);
      content.append(bar);
    } catch(error) { if (current === generation) failure(error); }
  }
  function explain(row) {
    const p = row.recovery || {};
    const card = element('section',undefined,'recovery-ledger');
    card.append(element('strong',row.name));
    const pct = Math.floor(row.progress*100);
    const copy = text(t('{0}% complete · {1} in total',{0:pct,1:trackerBytes(row.size)}));
    card.append(copy);
    if (p.status === 'observing' && Number.isInteger(p.minutes)) {
      card.append(text(t('No progress for {0} min. Automatic checks start after 15 min.',{0:p.minutes})));
    }
    if (p.status && p.status !== 'observing') {
      card.append(element('strong',caption(p),'recovery-state'));
      if (p.name) card.append(text(p.name));
      if (p.active || p.confirmed) card.append(text(t('{0} confirmed locally',{0:trackerBytes(p.confirmed || 0)})));
      if (p.seeding) card.append(text(t('The finished private copy continues seeding.')));
    }
    content.append(card);
  }
  function controls(row) {
    const bar = group();
    if (admin()) bar.append(command(t('Settings'),() => settings(row.hash)));
    if (row.recovery?.active) {
      const stop = command(t('Stop extra source'),async () => {
        busy(true);
        try {
          const result = await api('recovery/' + row.hash + '/stop?added=' + row.added_on,{});
          panel.close();
          showNotification(result.seeding ? t('The finished private copy continues seeding.') : caption(result),'success');
          void refresh();
        } catch(error) {failure(error);}
        finally {busy(false);}
      });
      stop.className = 'recovery-stop';
      bar.append(stop);
    } else if (row.progress < 1 && ['downloading','stalledDL','forcedDL'].includes(row.state)) {
      const find = command(t('Find more sources'),() => search(row));
      find.className = 'primary recovery-find';
      bar.append(find);
      const excluded = row.recovery?.excluded === true;
      const label = excluded ? 'Use automatic settings for this download' : 'Skip automatic help for this download';
      const toggle = command(t(label),async () => {
        busy(true);
        try {
          const value = await api('recovery/' + row.hash + '/automatic?added=' + row.added_on,{enabled:excluded},'PUT');
          row.recovery = value.excluded ? {status:'excluded',excluded:true} : undefined;
          panel.close();
          showNotification(t(value.excluded ? 'Automatic help off for this download' :
            'This download follows the automatic settings again.'),'success');
          void refresh();
        } catch(error) {failure(error);}
        finally {busy(false);}
      });
      toggle.className='recovery-auto-choice';
      content.append(toggle);
    } else if (row.progress < 1) {
      content.append(text(t('Keep the original running with all files selected and v1 metadata available.')));
    }
    if (bar.childElementCount) content.append(bar);
  }
  function open(row) {
    screen('Extra sources',row.hash);
    explain(row);
    if (row.recovery?.active) {
      content.append(text(t(row.recovery.managed ?
        'Stop only the extra download. Files stay on disk and completed private copies keep seeding.' :
        'Stop sharing verified pieces. Both existing downloads keep their current state.')));
    } else {
      if (row.progress < 1) content.append(text(t('Check your queue and allowed sources. You choose whether to start an extra download.')));
    }
    controls(row);
  }
  async function search(row) {
    const current = screen('Find more sources',row.hash);
    const progress = text(t(stage.pieces),'recovery-state pulse');
    progress.setAttribute('role','status');
    explain(row);
    content.append(progress,text(t('The check may take up to two minutes. You can close it at any time.')));
    async function poll() {
      try {
        const result = token ? await api('recovery/review/'+token) :
          await api('recovery/' + row.hash + '/find?added=' + row.added_on,{});
        if (generation !== current || !panel.open) {
          if (result.token && result.token !== token) void api('recovery/review/'+result.token+'/cancel',{}).catch(()=>{});
          return;
        }
        token = result.token;
        if (result.phase==='failed') throw new Error(result.message);
        if (result.phase!=='ready') {
          progress.textContent=t(stage[result.phase] || stage.search);
          timer = setTimeout(poll,1200);
          return;
        }
        paint(row,result);
      } catch (error) {
        if (generation !== current) return;
        content.replaceChildren();
        failure(error);
        controls(row);
      }
    }
    await poll();
  }
  function paint(row, result) {
    content.replaceChildren();
    if (result.private) content.append(text(t('Local transfers can count as downloads on private trackers and affect your ratio.')));
    const messages = {dht:'Enable DHT to find extra public sources.',private:'Approve the original tracker in Settings to help this private torrent.',
      tracker:'One or more trackers did not respond.', public:'Public search is unavailable.',busy:'The availability check is busy. Try again.'};
    for (const reason of result.issues || []) if (messages[reason]) content.append(text(t(messages[reason])));
    if (!result.choices.length && !result.issues?.length) content.append(text(t('No matching source yet')));
    if (result.choices.length) content.append(text(t('Only pieces that match the original checksums can be used.')));
    for (const option of result.choices) {
      const card = element('section',undefined,'recovery-choice');
      const local = option.kind==='local', peers = option.kind==='peers';
      const tag = element('small',local ? t('In your queue') : peers ? t('Same public torrent') :
        t(option.private?'Tracker':'Public source')+' · '+option.source,'recovery-source');
      card.append(tag,element('strong',option.name));
      if (local) card.append(text(t('{0} ready locally · no new download',{0:trackerBytes(option.gain)})));
      else if (peers) card.append(text(t('Offer recently observed peers to this download without adding a copy.')));
      else {
        const details = [trackerBytes(result.size)];
        if (option.covered === 100) details.push(t('100% measured'));
        if (Number.isInteger(option.seeders)) details.push(t('Seeders')+' '+option.seeders);
        if (Number.isFinite(option.free)) details.push(option.free+'% freeleech');
        if (option.double) details.push(t('Double upload'));
        card.append(text(details.join(' · ')));
        if (option.until) card.append(text(t('Expires {0}',{0:new Date(option.until * 1000).toLocaleString(locale())})));
        if (option.private) {
          if (!result.private) card.append(text(t('Local transfers can count as downloads on private trackers and affect your ratio.')));
          card.append(text(t('A temporary discount can end. Seeding rules still apply.')));
        }
        if (option.files?.length) {
          const list = element('details'), files = element('ul',undefined,'result-file-list');
          list.append(element('summary',t('Show files')+' (' + option.files.length + ')'));
          for (const f of option.files) {
            const item = element('li');
            item.append(element('span',f.path),element('span',trackerBytes(f.size)));
            files.append(item);
          }
          list.append(files);
          card.append(list);
        }
        card.append(text(t('Adds a separate copy. Stopping help keeps the files.')));
      }
      const activate = command(t(peers ? 'Find peers' : local ? 'Use verified pieces' : 'Start extra source'),async () => {
        busy(true);
        try {
          const result = await api('recovery/activate',{token,choice:option.choice});
          token=null;
          panel.close();
          showNotification(peers ? t('{0} peers offered to the client',{0:result.offered}) : caption(result),'success');
          void refresh();
        } catch(error) {
          token = null;
          content.replaceChildren();
          failure(error);
          controls(row);
        } finally {busy(false);}
      });
      activate.className = 'recovery-activate';
      card.append(activate);
      content.append(card);
    }
    if (admin()) content.append(command(t('Settings'),() => settings(row.hash)));
  }
  function label(item,row) {
    const status = row.recovery;
    if (!status || ['observing','none','paused','stopped','complete','excluded'].includes(status.status)) return;
    const badge = element('span',caption(status),'recovery-note');
    if (status.confirmed) badge.textContent += ' · ' + trackerBytes(status.confirmed);
    item.querySelector('.seed-identity')?.append(badge);
  }
  globalThis.MediaSeedRecovery = {open,label,refreshControls};
  refreshControls();
})();
