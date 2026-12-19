/* Compact seedbox view. All commands reuse the existing authenticated flows. */
(() => {
  const downloads = document.querySelector('#downloads');
  const flow = document.querySelector('#download-flow');
  if (!downloads || !flow) return;
  const workspace = document.querySelector('#workspace');
  workspace.dataset.torrentLayout = 'list';
  try { localStorage.removeItem('mediaseed.torrentLayout'); } catch {}

  const icon = path => `<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${path}</svg>`;
  const heading = downloads.querySelector('.downloads-heading');
  const title = heading.querySelector('h2');
  const total = element('span', undefined, 'seed-list-total');
  const actions = heading.querySelector('.actions'); actions.classList.add('seed-list-actions');
  actions.append(document.querySelector('#new-torrent'));
  title.append(total);

  // Keep every sort, source and paging option; place infrequent choices together.
  const filters = downloads.querySelector('.download-filters');
  const toolbar = filters.querySelector('.toolbar');
  const trackerLabel = element('label'); const trackerSelect = document.createElement('select');
  trackerSelect.id = 'tracker-filter'; trackerLabel.append(trackerSelect); toolbar.append(trackerLabel);
  const more = element('details', undefined, 'seed-list-options');
  const moreTitle = element('summary'); const moreFields = element('div', undefined, 'seed-list-option-fields');
  for (const id of ['sort-direction', 'page-size']) moreFields.append(document.querySelector('#' + id).closest('label'));
  moreFields.append(document.querySelector('#refresh'));
  more.append(moreTitle, moreFields); filters.append(more);
  for (const id of ['search', 'filter', 'tracker-filter', 'source-filter', 'sort']) toolbar.append(document.querySelector('#' + id).closest('label'));
  trackerSelect.onchange = () => {torrentPage = 1; renderTorrents();};
  heading.append(filters, actions);
  const proof = element('div', undefined, 'queue-evidence');
  proof.id = 'queue-evidence';
  const clientState = element('strong', t('Checking client'));
  clientState.setAttribute('role','status');
  const checkVPN = command('', () => document.querySelector('[data-view=vpn]').click());
  checkVPN.hidden = true;
  proof.append(clientState, element('span'), checkVPN);
  const proofHome = document.createComment('Queue connection warning');
  heading.after(proofHome, proof);

  const columns = [
    ['name', 'Name'], ['state', 'Status'], ['progress', 'Progress'], ['dlspeed', 'Download'],
    ['upspeed', 'Upload'], ['ratio', 'Ratio'], ['seeding_time', 'Seeding time'],
    ['added_on', 'Added'], ['', 'Actions'],
  ];
  const tableHeader = downloads.querySelector('.torrent-table-header');
  tableHeader.removeAttribute('aria-hidden'); tableHeader.replaceChildren();
  for (const [key, label] of columns) {
    const cell = key ? command('', () => {
      const sort = document.querySelector('#sort'), direction = document.querySelector('#sort-direction');
      direction.value = sort.value === key && direction.value === 'asc' ? 'desc' : 'asc';
      sort.value = key; sort.dispatchEvent(new Event('input'));
    }) : element('span');
    cell.className = 'seed-column seed-column-' + (key || label.toLowerCase());
    cell.dataset.label = label; cell.dataset.sortKey = key;
    if (key) cell.type = 'button'; tableHeader.append(cell);
  }

  // Four reference hops; motion represents measured client traffic, not disk I/O.
  const route = flow.querySelector('.download-route');
  const nodes = route.querySelectorAll('.download-route-node');
  nodes[2].querySelector('.route-icon').innerHTML = icon('<rect x="3" y="3" width="18" height="5" rx="2"/><rect x="3" y="10" width="18" height="5" rx="2"/><rect x="3" y="17" width="18" height="5" rx="2"/>');
  nodes[3].querySelector('.route-icon').innerHTML = icon('<ellipse cx="12" cy="5" rx="8" ry="3"/><path d="M4 5v14c0 4 16 4 16 0V5M4 12c0 4 16 4 16 0"/>');
  const metrics = element('div', undefined, 'seed-flow-metrics');
  const down = element('button', undefined, 'seed-flow-metric seed-rate-download');
  const up = element('button', undefined, 'seed-flow-metric seed-rate-upload');
  const ratio = command('', () => document.querySelector('[data-view=trackers]').click());
  const storage = command('', () => document.querySelector('#storage').scrollIntoView({block:'center', behavior:'instant'}));
  ratio.className = 'seed-flow-metric'; storage.className = 'seed-flow-metric';
  metrics.append(down, up, ratio, storage); flow.append(metrics);
  // Retain detailed account, queue and client information without repeating the banner.
  const overview = element('details', undefined, 'seed-overview-details');
  const overviewTitle = element('summary'); overview.append(overviewTitle);
  const statusCards = downloads.querySelector('.download-status-cards'); downloads.append(overview); overview.append(statusCards, downloads.querySelector('.automatic-activity'), downloads.querySelector('.client-details'));

  // Keep the search field ready on a phone. Narrow layouts disclose tools in place.
  const small = matchMedia('(max-width: 760px)');
  const quick = element('div', undefined, 'seed-quick-sort');
  const order = document.querySelector('#sort'), direction = document.querySelector('#sort-direction');
  const orderField = order.closest('label');
  orderField.classList.add('torrent-filter-field');
  const reverse = command('', () => {
    direction.value = direction.value === 'asc' ? 'desc' : 'asc';
    direction.dispatchEvent(new Event('input'));
    syncFilters();
  });
  reverse.id = 'reverse-downloads';
  function mobileSort() {
    if (small.matches) {
      quick.append(orderField, reverse);
      heading.append(quick);
    } else {
      toolbar.append(orderField);
      quick.remove();
    }
  }
  mobileSort();
  small.addEventListener('change',mobileSort);
  const toggle = command(t('Filters'), () => showFilters(!expanded));
  toggle.id = 'show-torrent-filters';
  toggle.type = 'button';
  filters.id = 'torrent-filters';
  toggle.setAttribute('aria-controls', filters.id);
  heading.prepend(toggle);
  const countRow = document.querySelector('#count').parentElement;
  let expanded = false;
  function showFilters(open) {
    expanded = open;
    if (!expanded) more.open = false;
    toggle.setAttribute('aria-expanded', String(open));
    filters.hidden = small.matches && !open;
    toggle.hidden = !small.matches;
    syncFilters();
  }
  function syncFilters() {
    const search = document.getElementById('search');
    const placeholder = t('Search torrents…');
    if (small.matches) {
      const ascending = direction.value === 'asc';
      const text = (ascending ? '↑ ' : '↓ ') + t(ascending ? 'Ascending' : 'Descending');
      const arrow = ascending ? '↑' : '↓';
      if (reverse.textContent !== arrow) reverse.textContent = arrow;
      reverse.title = text;
      reverse.setAttribute('aria-label', text + ' · ' + t(ascending ? 'Sort descending' : 'Sort ascending'));
    }
    if (search.placeholder !== placeholder) search.placeholder = placeholder;
    const active = ['filter','source-filter','tracker-filter'].filter(id => {
      const field = document.getElementById(id);
      return field.value && (id === 'tracker-filter' || field.value !== 'all');
    }).length;
    const label = t('Filters') + (active ? ' (' + active + ')' : '');
    if (toggle.textContent !== label) toggle.textContent = label;
    toggle.dataset.active = String(active > 0);
    // Always surface incomplete responses, pending removals and filtered totals.
    const age = Date.now() - lastTorrentSample;
    const hide = !active && !search.value &&
      !pendingRemovals.size && torrentSnapshotValid && age >= 0 && age < 30000 && (!small.matches || !expanded);
    if (hide && countRow.contains(document.activeElement)) search.focus();
    countRow.hidden = hide;
  }
  filters.addEventListener('keydown', event => {
    if (event.key === 'Escape' && small.matches) {
      if (more.open) { more.open = false; moreTitle.focus(); }
      else { showFilters(false); toggle.focus(); }
    }
  });
  small.addEventListener('change', () => showFilters(filters.contains(document.activeElement)));
  showFilters(false);

  let clientObserver = null;

  function renderClientProof() {
    const box = proof;
    const age = Date.now() - lastTorrentSample;
    const recent = torrentSnapshotValid && age >= 0 && age < 30000;
    const connected = downloadsEnabled && document.querySelector('#connection-flow').dataset.state === 'active';
    const quiet = recent && connected && torrents.length > 0;
    if (quiet && box.parentElement !== overview) overviewTitle.after(box);
    if (!quiet && box.parentElement === overview) proofHome.after(box);
    syncFilters();
    const time = lastTorrentSample ? new Date(lastTorrentSample).toLocaleTimeString(locale()) : null;
    const current = recent ? t("qBittorrent API responded at {0}", {0: time}) :
      time ? t("Last queue response at {0} · reconnecting", {0: time}) :
      t("Queue unavailable · check the VPN and torrent client");
    const hint = recent ? !torrents.length ? t("Empty queue") : "" :
      time && torrents.length ? t("Showing the previous list") : "";
    const profile = clientProfile || (!recent && lastClientProfile);
    box.dataset.current = String(recent);
    const title = recent ? t("Client connected") : t("Client unavailable");
    const state = box.querySelector('strong');
    if (state.textContent !== title) state.textContent = title;
    box.querySelector('span').textContent = [current, hint,
      profile ? t(clientProfile ? "Selected VPN · {0}" : "Previous VPN · {0}", {0: profile}) : ""].filter(Boolean).join(" · ");
    const button = box.querySelector('button');
    button.hidden = appRole !== "administrator" || (recent && connected);
    button.textContent = t("Check VPN");
    if (clientObserver) clearTimeout(clientObserver);
    if (recent) clientObserver = setTimeout(() => { renderClientProof(); renderSummary(); }, Math.max(100, 30050 - (Date.now() - lastTorrentSample)));
  }

  function syncTrackers() {
    const current = trackerSelect.value;
    const names = [...new Set(torrents.map(seedTracker))].sort((a,b) => a.localeCompare(b));
    // A temporarily missing selected tracker must not reset a user's filter.
    if (current && !names.includes(current)) names.push(current);
    const signature = JSON.stringify([names, locale()]);
    if (trackerSelect.dataset.signature === signature) return;
    trackerSelect.replaceChildren(new Option(t('All trackers'), ''), ...names.map(name => new Option(name, name)));
    trackerSelect.value = current; trackerSelect.dataset.signature = signature;
    trackerSelect.setAttribute('aria-label', t('Tracker'));
  }

  function metric(item, key, label, value, extra = '') {
    const cell = element('span', undefined, 'seed-list-metric seed-list-' + key + (extra ? ' ' + extra : ''));
    cell.append(element('small', t(label), 'seed-metric-label'), element('span', value, 'seed-metric-value'));
    cell.title = t(label) + ': ' + value; item.append(cell); return cell;
  }
  function decorate(item, row) {
    const validRate = value => typeof value === 'number' && Number.isFinite(value) && value >= 0 ? trackerBytes(value) + '/s' : '—';
    metric(item, 'download', 'Download', validRate(row.dlspeed), 'seed-live-metric');
    metric(item, 'upload', 'Upload', validRate(row.upspeed), 'seed-live-metric');
    const ratioValue = seedCreditRatio(row);
    metric(item, 'ratio', 'Credited upload ratio', trackerNumber(ratioValue), ratioValue >= 1 ? 'seed-ratio-positive' : '');
    const seconds = row.seeding_time;
    const time = typeof seconds === 'number' && Number.isFinite(seconds) && seconds >= 0
      ? seconds >= 86400 ? `${Math.floor(seconds/86400)} d ${Math.floor(seconds%86400/3600)} h` : seconds >= 3600 ? `${Math.floor(seconds/3600)} h ${Math.floor(seconds%3600/60)} min` : `${Math.floor(seconds/60)} min` : '—';
    metric(item, 'time', 'Active seeding', time);
    metric(item, 'added', 'Added', row.added_on > 0 ? new Date(row.added_on*1000).toLocaleString(locale(), {dateStyle:'short',timeStyle:'short'}) : '—');
    const progress = item.querySelector('progress');
    item.querySelector('.seed-progress-cell').append(element('span', progress?.dataset.follows && progress.dataset.follows !== 'download' ? t('Goal {0}%', {0:Math.round(progress.value*100)}) : `${Math.round((progress?.value || 0)*100)}%`, 'seed-list-percent'));
    const fileButton = command('', () => richDetails(row, 'files')); fileButton.type = 'button'; fileButton.className = 'seed-files-button';
    fileButton.innerHTML = icon('<path d="M3 7V5a2 2 0 0 1 2-2h5l2 3h7a2 2 0 0 1 2 2v11a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2Z"/>');
    fileButton.title = t('Files'); fileButton.setAttribute('aria-label', t('Files') + ': ' + row.name);
    item.querySelector('.actions').prepend(fileButton);
    globalThis.MediaSeedRecovery?.label(item,row);
  }

  function quantity(text) {
    const value = element('strong');
    const split = text.lastIndexOf(' ');
    if (split < 0) value.textContent = text;
    else value.append(document.createTextNode(text.slice(0, split) + ' '), element('span', text.slice(split + 1), 'seed-metric-unit'));
    return value;
  }

  const rateDialog = element('dialog'), rateChart = MediaSeedHistoryChart.mount();
  const rateTop = element('header'), rateClose = element('button'), rateLabel = element('h2');
  const rateStatus = element('p',undefined,'muted');
  rateDialog.id='rate-sheet';
  rateLabel.id='rate-title';
  rateDialog.setAttribute('aria-labelledby',rateLabel.id);
  rateClose.type='button';
  rateClose.onclick=() => rateDialog.close();
  rateTop.append(rateLabel,rateClose);
  rateDialog.append(rateTop,rateChart.figure,rateStatus);
  document.body.append(rateDialog);
  let rateKey='dl_info_speed', interrupted=false;
  const rateText=n=>Number.isFinite(n) ? trackerBytes(n) + '/s' : '—';
  function paintRate() {
    if (!rateDialog.open) return;
    const label=t(rateKey==='dl_info_speed'?'Download':'Upload');
    rateLabel.textContent=t('Transfer speed');
    rateClose.textContent=t('Close');
    rateStatus.textContent=t('Latest 24 measurements from this tab. The chart pauses when the client or VPN is unavailable.');
    if (torrents.length===500) rateStatus.textContent+=t(' · Traffic for the 500 displayed torrents');
    const samples=transferHistory.map(sample=>({at:sample.at/1000,stats:sample,gapBefore:sample.gap}));
    rateChart.update(samples,rateKey,{
      identity:'rates',label,interval:12,live:true,source:t('Live traffic'),
      color:rateKey==='dl_info_speed'?'var(--accent)':'var(--healthy, #57d5a5)',rightAxis:true,
      format:rateText,exact:rateText,when:at=>new Date(at*1000).toLocaleTimeString(locale()),
    });
  }
  // Keep the metric grid mounted during the one-second status check.
  // Emptying every button, even briefly, can shorten the page in WebKit.
  function setMetric(node, label, value) {
    if (!node.children.length) {
      node.append(label, value);
      return;
    }
    const [heading, number] = node.children;
    if (!heading.isEqualNode(label)) heading.replaceWith(label);
    if (!number.isEqualNode(value)) number.replaceWith(value);
  }
  function rateButton(node, key, label, value, help) {
    node.type='button';
    node.setAttribute('aria-haspopup','dialog');
    node.setAttribute('aria-label',t(help) + ' · ' + rateText(value));
    node.title=t(help);
    const heading=element('small',t(label));
    const last=transferHistory.at(-1);
    const line=transferHistory.filter(row=>last.at-row.at<=120000);
    if (value!=null && line.length>1) {
      const spark=element('span',undefined,'rate-spark');
      const ns='http://www.w3.org/2000/svg',svg=document.createElementNS(ns,'svg'),path=document.createElementNS(ns,'path');
      svg.setAttribute('viewBox','0 0 46 16');svg.setAttribute('aria-hidden','true');
      const maximum=Math.max(1,...line.map(row=>row[key]));
      const span=Math.max(1,last.at-line[0].at);
      const points=line.map(row=>({breakBefore:row.gap,x:1+44*(row.at-line[0].at)/span,y:14-row[key]/maximum*12}));
      path.setAttribute('d',MediaSeedHistoryChart.trace(points).path);
      svg.append(path);spark.append(svg);heading.append(spark);
    }
    setMetric(node, heading, quantity(rateText(value)));
    node.onclick=()=>{rateKey=key;rateDialog.showModal();paintRate();};
  }

  function setText(node, value) {
    if (node.textContent !== value) node.textContent = value;
  }

  function renderSummary() {
    globalThis.MediaSeedRecovery?.refreshControls();
    const active = flow.dataset.active === 'true';
    const age = Date.now() - lastTorrentSample;
    const traffic = active && torrentSnapshotValid && age >= 0 && age < 30000 ? torrentTraffic() : null;
    const last=transferHistory.at(-1);
    if (!traffic) interrupted=true;
    else if (!last || last.at!==lastTorrentSample) {
      transferHistory.push({...traffic,at:lastTorrentSample,gap:interrupted || !!last && lastTorrentSample-last.at>18000});
      transferHistory=transferHistory.slice(-24);
      interrupted=false;
    }
    rateButton(down,'dl_info_speed','Download',traffic?.dl_info_speed,'Show download speed');
    rateButton(up,'up_info_speed','Upload',traffic?.up_info_speed,'Show upload speed');
    paintRate();
    const account = appRole === 'viewer' ? null : (globalThis.MediaSeedTrackerRows || []).find(row => row.status === 'ok' && row.stats);
    setMetric(ratio, element('small', t('Ratio')), element('strong', trackerNumber(account?.stats?.ratio)));
    ratio.hidden = appRole === 'viewer'; ratio.title = account ? account.name + ' · ' + t('Tracker account totals') : t('Account data unavailable');
    const capacity = globalThis.MediaSeedStorage;
    const locations = capacity?.locations || (capacity ? [capacity] : []);
    const location = locations.find(row => row.id === capacity?.defaultLocation) || locations.find(row => row.id === 'local') || locations[0];
    const free = location?.available !== false ? location?.freeBytes : undefined;
    setMetric(storage, element('small', t('Free space')), quantity(trackerBytes(free)));
    storage.title = location ? t(location.label || 'Storage') + ' · ' + t('Free space') : t('Storage unavailable');
    storage.disabled = document.querySelector('#storage').hidden;
    const prefix = t('Torrents') + ' ';
    if (title.firstChild?.nodeValue !== prefix || total.parentNode !== title) {
      title.replaceChildren(document.createTextNode(prefix), total);
    }
    setText(total, torrentSnapshotValid && age >= 0 && age < 30000 ? '(' + torrents.filter(row => !pendingRemovals.has(row.hash)).length + ')' : '(—)');
    setText(moreTitle, t('Display options'));
    setText(overviewTitle, t('Account, queue and activity'));
    setText(document.querySelector('#filter option[value=all]'), t('All statuses'));
    setText(document.querySelector('#source-filter option[value=all]'), t('All sources'));
    const sort = document.querySelector('#sort').value, dir = document.querySelector('#sort-direction').value;
    for (const cell of tableHeader.children) {
      const selected = !!cell.dataset.sortKey && cell.dataset.sortKey === sort;
      setText(cell, t(cell.dataset.label) + (selected ? dir === 'asc' ? ' ↑' : ' ↓' : ''));
      if (cell.dataset.sortKey) cell.setAttribute('aria-label', t('Sort by {0}', {0:t(cell.dataset.label)}) + (selected ? ' · ' + t(dir === 'asc' ? 'Ascending' : 'Descending') : ''));
    }
    syncTrackers();
    syncFilters();
  }
  globalThis.MediaSeedList = {decorate, syncTrackers, renderSummary, renderClientProof};
  for (const control of [document.querySelector('#sort'), document.querySelector('#sort-direction')]) control.addEventListener('change', renderSummary);
  new MutationObserver(renderSummary).observe(document.documentElement, {attributes:true, attributeFilter:['lang']});
  renderSummary();
})();
