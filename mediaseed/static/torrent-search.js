/* One submission. The private APIs and VPN-only plugin jobs stay separate. */
(() => {
  const model = MediaSeedResults;
  const byId = id => document.getElementById(id);
  const page = byId('torrent-search'), form = byId('public-search-form');
  const output = byId('public-search-results'), status = byId('public-search-status');
  const previous = byId('native-search-previous'), next = byId('native-search-next'), stop = byId('native-search-stop');
  const automatic = byId('search-auto-toggle'), freeButton = byId('search-free');
  const refine = byId('native-result-filters'), provider = byId('search-provider');
  const min = byId('native-search-min'), auto = byId('native-search-auto');
  const sort = byId('native-search-sort'), direction = byId('native-search-direction');
  const sheet = byId('search-sheet'), sheetTitle = byId('search-sheet-title'), body = byId('search-sheet-content');
  const state = new Map(), accounts = new Map(), observations = new Map(), expanded = new Set(), priority = new Set();
  const names = new Map(), openNames = new Set(), retries = new Map();
  const scope = () => form.elements.scope.value;
  const button = (label, action, kind = '') => {
    const node = element('button',label,kind);
    node.type = 'button';
    node.onclick = action;
    return node;
  };
  const art = {
  "search": "<circle cx=\"10.5\" cy=\"10.5\" r=\"6.5\"/><path d=\"m16 16 5 5\"/>",
  "info": "<circle cx=\"12\" cy=\"12\" r=\"9\"/><path d=\"M12 11v5m0-9h.01\"/>",
  "help": "<circle cx=\"12\" cy=\"12\" r=\"9\"/><path d=\"M9.3 9a2.8 2.8 0 0 1 5.4 1c0 2-2.7 2-2.7 3.5M12 17h.01\"/>",
  "stack": "<path d=\"m12 3 10 5-10 5L2 8zM2 12.5l10 5 10-5M2 17l10 5 10-5\"/>",
  "globe": "<circle cx=\"12\" cy=\"12\" r=\"9\"/><ellipse cx=\"12\" cy=\"12\" rx=\"4\" ry=\"9\"/><path d=\"M3 12h18\"/>",
  "lock": "<rect x=\"4.5\" y=\"10\" width=\"15\" height=\"11\" rx=\"2.5\"/><path d=\"M8 10V7a4 4 0 1 1 8 0v3M12 14.5v2\"/>",
  "desc": "<path d=\"M4 5h10M4 10h7M4 15h4M17 7v13m-4-4 4 4 4-4\"/>",
  "asc": "<path d=\"M4 5h4M4 10h7M4 15h10m3 2V4m-4 4 4-4 4 4\"/>",
  "tune": "<path d=\"M3 6h4m4 0h10M3 12h10m4 0h4M3 18h4m4 0h10\"/><circle cx=\"9\" cy=\"6\" r=\"2\"/><circle cx=\"15\" cy=\"12\" r=\"2\"/><circle cx=\"9\" cy=\"18\" r=\"2\"/>",
  "gift": "<rect x=\"3\" y=\"8\" width=\"18\" height=\"4\" rx=\"1\"/><path d=\"M5 12v9h14v-9M12 8v13M12 8C4 8 4 3 7 3c3 0 4 3 5 5 1-2 2-5 5-5 3 0 3 5-5 5Z\"/>",
  "spark": "<path d=\"m12 3 2.4 6.6L21 12l-6.6 2.4L12 21l-2.4-6.6L3 12l6.6-2.4Z\"/>",
  "check": "<path d=\"m4 12 5 5L20 6\"/>",
  "plus": "<path d=\"M5 12h14M12 5v14\"/>",
  "files": "<rect x=\"7\" y=\"3\" width=\"13\" height=\"15\" rx=\"2\"/><path d=\"M4 7v12a2 2 0 0 0 2 2h10M11 8h5m-5 4h4\"/>",
  "close": "<path d=\"m6 6 12 12M6 18 18 6\"/>",
  "upload": "<path d=\"M12 20V4m-6 6 6-6 6 6\"/>",
  "download": "<path d=\"M12 4v16m-6-6 6 6 6-6\"/>",
  "signal": "<path d=\"M4 19v-3m5 3v-7m5 7V8m5 11V4\"/>",
  "box": "<path d=\"M3 8l9-5 9 5-9 5-9-5zm0 0v9l9 5 9-5V8m-9 5v9\"/>",
  "clock": "<circle cx=\"12\" cy=\"12\" r=\"9\"/><path d=\"M12 7v5l4 2\"/>"
};
  function glyph(name) {
    // The paths are local constants. No source, tracker or filename goes into SVG.
    const node = document.createElementNS('http://www.w3.org/2000/svg','svg');
    for (const [k,v] of Object.entries({viewBox:'0 0 24 24',fill:'none',stroke:'currentColor',
      'stroke-linecap':'round','stroke-linejoin':'round','stroke-width':1.85,'aria-hidden':'true'})) node.setAttribute(k,v);
    node.innerHTML = art[name];
    node.classList.add('glyph-' + name);
    return node;
  }
  for (const node of document.querySelectorAll('[data-symbol]')) node.prepend(glyph(node.dataset.symbol));
  const symbol = (name,label,css = '') => {
    const span = element('span',label,css);
    span.prepend(glyph(name));
    return span;
  };
  const fileSize = n => {
    if (!Number.isFinite(n) || n < 0) return t('Size unknown');
    const unit = n >= 2**40 ? 4 : n >= 2**30 ? 3 : n >= 2**20 ? 2 : n >= 1024 ? 1 : 0;
    return (n/1024**unit).toLocaleString(locale(), {maximumFractionDigits:2}) + ' ' + ['B','KiB','MiB','GiB','TiB'][unit];
  };
  let filters = model.defaults(), query = null, available = [], loadedScope;
  let generation = 0, cycle = 0, offset = 0, timer, token = '', running = false, measuring = false;
  let supported = false, queueTimer, expiryTimer, visibleRows = [], publicRows = [], total = 0, unfiltered = 0, truncated = false;
  let dialogRefresh, lastSignature, preparing = false;
  function preferences(load) {
    if (!signedInScope) return;
    const key = 'mediaseed.search.v1.' + signedInScope;
    const {minSeeders, sort:field, direction:order, auto:check} = filters;
    try {
      if (!load) {
        localStorage.setItem(key,JSON.stringify({minSeeders, sort:field, direction:order, auto:check}));
      } else if (loadedScope !== signedInScope) {
        loadedScope = signedInScope;
        const saved = JSON.parse(localStorage.getItem(key) || '{}');
        if ([...sort.options].some(o => o.value === saved.sort)) filters.sort = saved.sort;
        if (['asc','desc'].includes(saved.direction)) filters.direction = saved.direction;
        if (Number.isInteger(saved.minSeeders) && saved.minSeeders >= 0 && saved.minSeeders <= 9999999) filters.minSeeders = saved.minSeeders;
        filters.auto = saved.auto !== false;
      }
    } catch { /* Optional display preferences. Queries and source names stay in memory. */ }
  }
  function show(title, pane = 'detail') {
    sheetTitle.textContent = t(title);
    body.replaceChildren();
    dialogRefresh = undefined;
    body.hidden = pane !== 'detail';
    refine.hidden = !body.hidden;
    byId('search-filter-pane').hidden = pane !== 'filters';
    byId('reset-search-filters').hidden = pane !== 'filters';
    if (!sheet.open) sheet.showModal();
    sheet.scrollTop = 0;
    sheetTitle.focus({preventScroll:true});
  }
  sheet.querySelector('.search-close').onclick = () => sheet.close();
  sheet.addEventListener('close', () => { if (!sheet.open) { dialogRefresh = undefined; body.replaceChildren(); } });
  function providerOptions() {
    const pick = provider.value;
    provider.replaceChildren(new Option(t(scope() === 'all' ? 'All sources' : scope() === 'public' ? 'All enabled plugins' : 'All trackers'), ''));
    if (scope() !== 'public') for (const a of accounts.values()) provider.append(new Option(t('Tracker') + ' · ' + a.name, 'tracker:' + a.id));
    if (scope() !== 'private') for (const p of available) if (p.enabled) provider.append(new Option(t('Public') + ' · ' + (p.fullName || p.name), 'plugin:' + p.name));
    for (const value of [pick,filters.provider]) if (value && [...provider.options].some(o => o.value === value)) {
      provider.value = value;
      break;
    }
  }
  function fieldVisibility() {
    byId('search-perks').hidden = scope() === 'public' || provider.value.startsWith('plugin:');
    byId('search-checks').hidden = scope() === 'private' || provider.value.startsWith('tracker:');
    min.disabled = refine.elements.availability.value === 'dead';
    min.value = min.disabled ? 0 : min.value;
  }
  function fillFields(values) {
    providerOptions();
    provider.value = values.provider;
    sort.value = values.sort;
    direction.value = values.direction;
    min.value = values.minSeeders;
    auto.checked = values.auto;
    refine.elements.availability.value = values.availability;
    refine.elements.free.value = values.free;
    for (const key of model.benefits) refine.elements[key].checked = values[key];
    fieldVisibility();
  }
  function tools() {
    const allowBrowse = !model.includesPublic(filters,scope());
    form.elements.query.required = !allowBrowse;
    form.elements.query.minLength = allowBrowse ? 0 : 2;
    const pub = scope() === 'public' || filters.provider.startsWith('plugin:');
    freeButton.hidden = pub;
    freeButton.setAttribute('aria-pressed',String(filters.free === '100'));
    automatic.hidden = !pub;
    automatic.setAttribute('aria-pressed',String(filters.auto));
    const label = [...sort.options].find(o => o.value === filters.sort).textContent;
    const sortButton = byId('search-order'), reverse = byId('search-dir');
    sortButton.replaceChildren(element('span',label), glyph(filters.direction));
    const icon = filters.direction === 'desc' ? '↓' : '↑';
    sortButton.setAttribute('aria-label', t('Sort by') + ' · ' + label + ' ' + icon);
    reverse.replaceChildren(glyph(filters.direction));
    reverse.setAttribute('aria-label', t(filters.direction === 'desc' ? 'Sort ascending' : 'Sort descending'));
    reverse.title = reverse.getAttribute('aria-label');
    const active = byId('active-search-filters');
    active.replaceChildren();
    function flag(text,patch) {
      const remove = button(text, () => change({...filters,...patch}));
      remove.append(glyph('close'));
      remove.setAttribute('aria-label',t('Remove filter') + ' · ' + text);
      active.append(remove);
    }
    const selected = [...provider.options].find(o => o.value === filters.provider);
    if (filters.provider) flag(selected?.text || t('Source unavailable'),{provider:''});
    if (filters.minSeeders !== 1 && filters.availability !== 'dead') flag(t('Min. {count}',{count:filters.minSeeders}),{minSeeders:1});
    if (filters.availability !== 'all') flag(t(filters.availability === 'alive' ? 'Has seeders' : 'No seeders'),{availability:'all',minSeeders:1});
    if (filters.free && filters.free !== '100') flag([...refine.elements.free.options].find(o => o.value === filters.free).textContent,{free:''});
    for (const key of model.benefits) if (filters[key]) flag(refine.elements[key].parentNode.textContent,{[key]:false});
    if (!filters.auto && !pub && model.includesPublic(filters,scope())) flag(t('Auto check off'),{auto:true});
    active.hidden = !active.childElementCount;
    if (query === null) status.textContent = t(model.includesPublic(filters,scope()) && scope() === 'all' ? 'Searches public plugins and your trackers.' : allowBrowse ? 'Search without a title to browse the selected trackers.' : 'Enter a search term.');
  }
  byId('native-filter-toggle').onclick = () => {fillFields(filters); show('Filters','filters');};
  byId('search-order').onclick = () => {fillFields(filters); show('Sort by','sort');};
  byId('search-dir').onclick = () => change({...filters,direction:filters.direction === 'desc' ? 'asc' : 'desc'});
  provider.onchange = fieldVisibility;
  refine.elements.availability.onchange = () => {
    if (min.disabled) min.value = '1';
    fieldVisibility();
  };
  byId('reset-search-filters').onclick = () => fillFields(model.defaults());
  refine.onsubmit = event => {
    event.preventDefault();
    if (!refine.reportValidity()) return;
    const next = {...model.defaults(), sort:sort.value, direction:direction.value, auto:auto.checked,
      minSeeders:min.valueAsNumber, availability:refine.elements.availability.value, provider:provider.value};
    if (!byId('search-perks').hidden) {
      next.free = refine.elements.free.value;
      for (const key of model.benefits) next[key] = refine.elements[key].checked;
    }
    sheet.close();
    change(next);
  };
  freeButton.onclick = () => change({...filters,free:filters.free === '100' ? '' : '100'});
  automatic.onclick = () => change({...filters,auto:!filters.auto});
  byId('search-badges').onclick = () => {
    show('Labels');
    for (const [icon,title,help] of [
      ['lock','Tracker','Private results come from the selected account. Only Show files and Add torrent fetch the torrent file.'],
      ['globe','Public','Only known public plugins can be measured. Reported seeders and measured availability are different observations.'],
      ['gift','Freeleech','100 % means no counted download. At 50 %, an 8 GiB download counts as about 4 GiB. Unknown benefits are never assumed.'],
      ['clock','Global freeleech','Applies to one account until the indicated time. The tracker determines the final cost.'],
      ['upload','Double upload','The tracker may credit twice the uploaded data. Seeding rules still apply.'],
      ['spark','Featured','Internal and refundable releases follow the rules of the individual tracker.'],
      ['stack','Compare sources','Similar titles with the same byte count are suggestions. This does not establish identical files.'],
    ]) body.append(symbol(icon,t(title),'search-origin'),element('p',t(help),'muted'));
  };

  function paintFiles(box, measured) {
    box.replaceChildren();
    if (measured?.status === 'checking' || measured?.status === 'queued') {
      box.append(element('p', t(measured.status === 'checking' ? 'Retrieving file names and sizes…' : 'Waiting for measurement'), 'muted'));
      return;
    }
    const files = measured?.files || [];
    if (!files.length) {
      box.append(element('p', t('File list unavailable. Try checking again or open Files in Downloads once metadata arrives.'), 'muted'));
      return;
    }
    if (measured.truncated) box.append(element('p', t('Showing {shown} of {total} files', {shown:files.length,total:measured.fileCount}), 'muted'));
    const list = element('ul', undefined, 'result-file-list');
    list.setAttribute('aria-label', t('File list'));
    list.tabIndex = 0;
    for (const file of files) {
      const row = element('li');
      row.append(element('bdi', file.path), element('span', bytes(file.size)));
      list.append(row);
    }
    box.append(list);
  }
  function previewBox() {
    const section = element('details', undefined, 'result-file-preview');
    const head = element('summary',t('Show files'));
    const box = element('div');
    head.prepend(glyph('files'));
    section.append(head);
    section.addEventListener('toggle',() => {box.hidden = !section.open;});
    return {section, head, box};
  }
  const trackerManifests = new Map();
  function trackerPreview(item,account,row,preview) {
    const {section,head,box} = preview;
    const key = resultKey(row);
    const current = generation;
    head.title = t('Open the list to retrieve metadata from this tracker.');
    item.append(section);
    showFileArea(section,box,item);
    section.ontoggle = async () => {
      if (!section.isConnected) return;
      if (!section.open) { expanded.delete(key); box.replaceChildren(); return; }
      expanded.add(key);
      paintFiles(box,{status:'checking'});
      try {
        const suffix = row.proof ? '?proof=' + encodeURIComponent(row.proof) : '';
        if (!trackerManifests.has(key)) {
          if (trackerManifests.size >= 24) trackerManifests.delete(trackerManifests.keys().next().value);
          trackerManifests.set(key,api('trackers/' + encodeURIComponent(account) + '/torrents/' + encodeURIComponent(row.id) + '/files' + suffix,{}));
        }
        const info = await trackerManifests.get(key);
        if (!section.isConnected || !section.open || current !== generation) return;
        paintFiles(box,info);
        if (info.fileCount) head.replaceChildren(glyph('files'),t('Show files ({count})',{count:info.fileCount}));
      } catch (error) {
        if (current !== generation) return;
        trackerManifests.delete(key);
        paintFiles(box,null);
        if (section.isConnected) notify(error);
      }
    };
  }
  function keyOf(row) {
    return JSON.stringify([token, row.index, row.key || row.name, row.source, row.size]);
  }
  function resultKey(row) {
    return row.account ? JSON.stringify([row.account,row.id,row.proof]) : keyOf(row);
  }
  // Incoming sources can reorder the results. Follow the open preview the
  // reader can actually see, never a later scroll or a row from a new query.
  function readingPosition() {
    const previews = new Map();
    let anchor;
    for (const card of output.children) {
      const preview = card.preview;
      if (!preview?.section.open) continue;
      const list = preview.box.querySelector('.result-file-list');
      previews.set(card.resultKey, {preview, list, top:list?.scrollTop, left:list?.scrollLeft});
      const visible = node => {
        const rect = node?.getBoundingClientRect();
        return rect && rect.bottom > 0 && rect.top < innerHeight;
      };
      const node = page.hidden ? null : visible(list) ? list : visible(preview.head) ? preview.head : null;
      if (node && (!anchor || card.contains(document.activeElement))) {
        anchor = {node, y:node.getBoundingClientRect().top};
      }
    }
    return {
      previews,
      restore() {
        for (const {list,top,left} of previews.values()) {
          if (!list?.isConnected) continue;
          if (list.scrollTop !== top) list.scrollTop = top;
          if (list.scrollLeft !== left) list.scrollLeft = left;
        }
        if (!anchor?.node.isConnected) return;
        const dy = anchor.node.getBoundingClientRect().top - anchor.y;
        if (Math.abs(dy) >= 1) window.scrollBy({top:dy,behavior:'instant'});
      }
    };
  }
  function repaint() {
    const position = readingPosition();
    for (const card of output.children) card.updateMeasurement?.();
    position.restore();
  }
  function schedule(delay = 0) {
    clearTimeout(queueTimer);
    if (!token || page.hidden || document.hidden || !supported || measuring || appRole === 'viewer') return;
    queueTimer = setTimeout(() => void measure(), delay);
  }
  function storeMeasurement(key, value) {
    if (observations.size >= 100 && !observations.has(key)) {
      const evict = [...observations.keys()].find(k => !visibleRows.some(r => keyOf(r) === k));
      if (evict) { observations.delete(evict); expanded.delete(evict); retries.delete(evict); names.delete(evict); openNames.delete(evict); }
    }
    observations.set(key, value);
  }
  async function measure() {
    if (measuring || !token || !supported || page.hidden || document.hidden) return;
    const search = token;
    const eligible = visibleRows.filter(row => row.canMeasure && (priority.has(keyOf(row)) ||
      (filters.auto && !observations.has(keyOf(row)))));
    const rank = row => priority.has(keyOf(row)) ? 0 : retries.has(keyOf(row)) ? 2 : 1;
    eligible.sort((a,b) => rank(a) - rank(b));
    // Limit serial plugin work, but still measure up to six direct topics together.
    const manualRow = eligible.find(row => priority.has(keyOf(row)));
    let lookups = 0;
    const batch = (manualRow ? [manualRow] : eligible.filter(row => !row.needsLookup || ++lookups <= 3).slice(0,6))
      .map(row => ({row,key:keyOf(row)}));
    if (!batch.length) return;
    const manual = batch.some(({key}) => priority.has(key));
    measuring = true;
    for (const {key} of batch) {
      priority.delete(key);
      storeMeasurement(key, {status:'checking'});
    }
    repaint();
    const unknown = reason => ({status:'unknown', reason, checkedAt:Date.now()/1000, durationMs:0});
    try {
      const data = await api('search/' + search + '/measure', {indexes:batch.map(({row}) => row.index)});
      if (search !== token) return;
      for (const {row,key} of batch) {
        const value = data.observations?.find(v => v.index === row.index && v.key === row.key);
        if (value?.fullName || value?.files?.length) {
          const preview = names.get(key) || {};
          if (value.fullName) preview.fullName = value.fullName;
          if (value.files?.length) Object.assign(preview, {files:value.files,fileCount:value.fileCount,truncated:value.truncated});
          names.set(key,preview);
        }
        const attempts = retries.get(key) || 0;
        if ((value?.reason === 'deferred' && attempts < 3) || (['busy','lookupTimeout','timeout'].includes(value?.reason)
            && !attempts && (manual || expanded.has(key) || openNames.has(key) || row.seeders > 0))) {
          retries.set(key, attempts + 1);
          observations.delete(key);
          if (value.reason === 'deferred' || manual || expanded.has(key) || openNames.has(key)) priority.add(key);
          continue;
        }
        if (value?.reason === 'changed' && !visibleRows.some(r => keyOf(r) === key)) observations.delete(key);
        else storeMeasurement(key, value || unknown('changed'));
      }
    } catch (error) {
      if (search === token) {
        for (const {key} of batch) storeMeasurement(key,unknown('unavailable'));
        if (manual) notify(error);
      }
    } finally {
      measuring = false;
      repaint();
      schedule(batch.some(({key}) => retries.has(key) && !observations.has(key)) ? 1600 : 300);
    }
  }
  document.addEventListener('visibilitychange', () => {
    if (document.hidden) clearTimeout(queueTimer);
    else schedule();
  });
  function probeButton(row, details, current, search, actions, preview) {
    const key = keyOf(row);
    const result = element('div', undefined, 'search-measurement');
    result.setAttribute('role','status');
    result.setAttribute('aria-live','polite');
    details.append(result);
    const {section,head,box} = preview;
    if (supported && row.canMeasure) {
      actions.append(section);
      showFileArea(section,box,actions);
    }
    const request = async () => {
      if (current !== generation || observations.get(key)?.status === 'checking') return;
      if (supported) {
        priority.add(key);
        observations.delete(key);
        repaint();
        schedule();
        return;
      }
      storeMeasurement(key,{status:'checking'});
      render();
      try {
        const measured = await api('search/' + search + '/probe?index=' + row.index, {});
        if (search === token) storeMeasurement(key, measured);
      } catch (error) {
        observations.delete(key);
        if (current === generation) notify(error);
      } finally { if (search === token) repaint(); }
    };
    async function readPreview() {
      if (!row.key || !supported || !row.canMeasure || names.get(key)?.loading) return;
      const params = new URLSearchParams({index:row.index,key:row.key});
      names.set(key,{...names.get(key),loading:true});
      repaint();
      try {
        const info = await api('search/' + search + '/preview?' + params, {});
        if (search !== token || current !== generation) return;
        if (info.key !== row.key || info.index !== row.index) throw new Error();
        names.set(key,{...names.get(key),...info,loading:false,done:true});
      } catch {
        if (search !== token || current !== generation) return;
        names.set(key,{...names.get(key),loading:false,failed:true});
      }
      repaint();
    }
    details.parentNode.readPreview = readPreview;
    section.ontoggle = () => {
      if (!section.isConnected) return;
      if (section.open) {
        expanded.add(key);
        if (!observations.has(key)) void request();
        const cached = names.get(key);
        if (!observations.get(key)?.files?.length && !cached?.done && row.needsLookup) void readPreview();
        render();
      } else {
        expanded.delete(key);
        box.replaceChildren();
      }
    };
    const button = element('button');
    button.type = 'button';
    button.append(glyph('signal'));
    button.onclick = request;
    let last;
    function render() {
      details.parentNode.updateTitle();
      const measured = observations.get(key);
      const cached = names.get(key);
      const listing = measured?.files?.length ? measured : cached?.files?.length ? cached : measured;
      const waiting = !measured && supported && row.canMeasure && (filters.auto || priority.has(key));
      button.hidden = supported && !row.canMeasure;
      const label = measured?.status === 'checking' ? t('Checking…') : measured ? t('Check again') : t('Check availability');
      button.title = label;
      button.replaceChildren(glyph('signal'),element('span',label));
      button.disabled = measured?.status === 'checking' || priority.has(key);
      button.setAttribute('aria-label', button.textContent + ' · ' + row.name);
      const identity = listing || (waiting ? 'waiting' : 'idle');
      if (last === identity && (!section.open || box.childElementCount) && listing === measured) return;
      last = identity;
      head.replaceChildren(glyph('files'),listing?.fileCount ? t('Show files ({count})',{count:listing.fileCount}) : t('Show files'));
      if (section.open && (preview.sample !== identity || !box.childElementCount)) {
        paintFiles(box, listing || {status:'queued'});
        preview.sample = identity;
      }
      if (waiting || button.hidden) {
        result.hidden = false;
        result.dataset.observation = 'queued';
        result.textContent = t(waiting ? 'Waiting for measurement' : 'Only known public sources can be checked.');
      } else showMeasurement(result,measured);
    }
    button.dataset.probe = String(row.index);
    details.parentNode.updateMeasurement = render;
    render();
    return button;
  }
  function showMeasurement(container, observation) {
    container.replaceChildren();
    container.hidden = !observation;
    if (!observation) return;
    container.dataset.observation = observation.status;
    if (observation.status === 'checking') {
      container.textContent = t('Checking via VPN… No download will start.');
      return;
    }
    const reasons = {
      private: t('Only known public sources can be checked.'),
      changed: t('This result changed. Search again to check it.'),
      update: t('Update MediaVPN to check availability.'),
      deferred: t('The source took too long to return the torrent details.'),
      busy: t('Another check is running. Try again shortly.'),
      metadata: t('The source did not return verifiable metadata.'),
      lookupTimeout: t('The source took too long to return the torrent details.'),
      timeout: t('No peers confirmed availability in time. The seeder count comes from the source.'),
      unavailable: t('Check your VPN connection and try again.'),
    };
    const label = observation.status === 'seeder' ? t(observation.seeds === 1 ? '100% available · 1 connected seeder' : '100% available · {count} connected seeders', {count: observation.seeds})
      : observation.status === 'complete' ? t('All pieces observed')
      : observation.status === 'partial' ? t('{percent}% of pieces observed', {percent: observation.percent})
      : t('Availability unconfirmed');
    const when = new Date(observation.checkedAt * 1000).toLocaleTimeString(locale());
    const seconds = (observation.durationMs / 1000).toLocaleString(locale(), {maximumFractionDigits:1, minimumFractionDigits:1});
    container.append(element('strong', label), element('span', t('Checked at {time} in {seconds} s', {time:when, seconds}), 'muted measurement-time'));
    if (observation.status === 'unknown') container.append(element('span', reasons[observation.reason] || reasons.unavailable));
  }


  function sourceLabel(row) {
    return symbol(row.account ? 'lock' : 'globe',
      t(row.account ? 'Tracker' : 'Public source') + ' · ' + row.source,
      'search-origin ' + (row.account ? 'is-private' : 'is-public'));
  }
  const stat = (name, value, label) => {
    const node = symbol(name,'','stat-' + name);
    node.append(element('b',value), ...(label ? [document.createTextNode(label)] : []));
    return node;
  };
  function facts(row) {
    const list = element('div',undefined,'result-facts');
    list.append(stat('box',fileSize(row.size)),stat('upload',row.seeders ?? '–',t('seeders')),
        stat('download',row.leechers ?? '–',t('leechers')));
    const extra = [row.category,row.resolution,row.release_year].filter(v => v && !row.name.toLowerCase().includes(String(v).toLowerCase()));
    if (extra.length) list.append(element('span',extra.join(' · '),'result-type'));
    return list;
  }
  function costs(row) {
    const rate = model.discount(row, accounts.get(row.account));
    const detail = element('div',undefined,'result-cost');
    const charge = rate.cost == null ? t('Unknown') : '≈ ' + fileSize(rate.cost);
    detail.append(element('span',t('Counted download')),element('strong',charge));
    if (rate.projected != null) detail.append(element('span',t('Estimated ratio')),
      element('b', rate.projected.toLocaleString(locale(),{maximumFractionDigits:3})));
    if (rate.endsAt) detail.append(element('small',t('Global freeleech · until {0}',{0:new Date(rate.endsAt).toLocaleString(locale(),{dateStyle:'short',timeStyle:'short'})})));
    else if (!rate.globalKnown) detail.append(element('small',t('Global freeleech status unknown')));
    if (!rate.fresh) detail.append(element('small',t('Search again for current benefits.')));
    return detail;
  }
  function perks(row, interactive) {
    const strip = element('div',undefined,'result-tags');
    strip.append(sourceLabel(row));
    if (!row.account) return strip;
    const {free,endsAt,fresh} = model.discount(row, accounts.get(row.account));
    const name = endsAt ? t('Global freeleech') : free == null ? t('Freeleech unknown') : free + ' % freeleech';
    const mark = interactive ? button(name, () => compare([row])) : element('span',name);
    mark.className = 'result-chip ' + (free === 100 ? 'full' : free ? 'partial' : free == null ? 'missing' : '');
    if (free === 100) mark.prepend(glyph(endsAt ? 'clock' : 'gift'));
    if (interactive) {
      mark.setAttribute('aria-haspopup','dialog');
      mark.setAttribute('aria-label',name + ' · ' + t('Counted download') + ' · ' + row.source);
      mark.title = t('Counted download');
    }
    strip.append(mark);
    if (fresh && row.double_upload === true) strip.append(symbol('upload',t('Double upload'),'result-chip double'));
    if (fresh && row.featured === true) strip.append(symbol('spark',t('Featured'),'result-chip featured'));
    if (fresh && row.internal === true) strip.append(element('span',t('Internal'),'result-chip'));
    if (fresh && row.refundable === true) strip.append(element('span',t('Refundable'),'result-chip'));
    return strip;
  }
  function compare(group) {
    show(group.length > 1 ? 'Compare sources' : 'Tracker benefits');
    const current = generation, search = token;
    const items = [];
    if (group.length > 1) body.append(element('p',t('Similar titles with the same byte count are suggestions. This does not establish identical files.'),'muted'));
    for (const row of group) {
      const item = element('article',undefined,'source-choice');
      const info = element('div');
      item.append(info,addButton(row,current,search));
      body.append(item);
      items.push({info,row});
    }
    if (group.some(r => r.account)) body.append(element('p',t('Estimate for the complete release. The tracker determines the final cost and seeding rules.'),'muted'));
    dialogRefresh = () => {
      for (const {info,row} of items) {
        info.replaceChildren(perks(row,false),element('strong',row.name),facts(row));
        if (row.account) info.append(costs(row));
      }
    };
    dialogRefresh();
  }
  function addButton(row, current, search) {
    const add = command(t('Add torrent'),async () => {
      if (preparing || addingTorrent || current !== generation) return;
      if (sheet.open) sheet.close();
      if (document.querySelector('dialog[open]')) throw new Error(t('Finish the open dialog first.'));
      const active = () => current === generation && !page.hidden && appRole !== 'viewer';
      preparing = true;
      add.replaceChildren(t('Preparing torrent…'));
      try {
        if (row.account) {
          await openTrackerDownload(row.account,row,active);
          return;
        }
        const prepared = await api('search/' + search + '/prepare?' + new URLSearchParams({index:row.index,...(row.key ? {key:row.key} : {})}), {});
        if (!active() || token !== search) return;
        if (addingTorrent || document.querySelector('dialog[open]')) throw new Error(t('Finish the open dialog first.'));
        retryAddDraft = false;
        openAdd();
        if (prepared.magnet) {
          const mode = addForm.querySelector('[name=mode][value=magnet]');
          mode.checked = true; mode.dispatchEvent(new Event('change', {bubbles:true}));
          const input = byId('add-magnet'); input.value = prepared.magnet;
          input.dispatchEvent(new Event('input',{bubbles:true}));
        } else {
          const data = Uint8Array.from(atob(prepared.base64), char => char.charCodeAt(0));
          const mode = addForm.querySelector('[name=mode][value=file]');
          mode.checked = true; mode.dispatchEvent(new Event('change',{bubbles:true}));
          selectTorrentFiles([new File([data],prepared.name,{type:'application/x-bittorrent',lastModified:0})]);
        }
      } finally {
        preparing = false;
        add.replaceChildren(glyph('plus'),t('Add torrent'));
      }
    });
    add.prepend(glyph('plus'));
    add.dataset.searchAdd = row.account ? row.account + ':' + row.id : String(row.index);
    return add;
  }
  function resultTitle(card, row, details) {
    const key = card.resultKey, clipped = /(?:\.{2,}|…)\s*$/.test(row.name);
    const heading = element('h2',row.name);
    details.append(heading);
    card.updateTitle = () => {};
    if (!clipped && row.name.length < 65) return;
    const toggle = button('', () => {
      if (openNames.has(key)) openNames.delete(key);
      else {
        openNames.add(key);
        if (clipped && !row.account && !names.get(key)?.fullName && !names.get(key)?.done) void card.readPreview?.();
      }
      card.updateTitle();
    },'result-name-toggle');
    const hint = element('small',undefined,'muted');
    details.append(toggle,hint);
    card.updateTitle = () => {
      const open = openNames.has(key), extra = names.get(key);
      const full = extra?.fullName;
      const title = open && full ? full : row.name;
      if (heading.textContent !== title) heading.textContent = title;
      heading.classList.toggle('result-compact', !open);
      const label = t(open ? 'Show less' : 'Show full name');
      if (toggle.textContent !== label) toggle.textContent = label;
      toggle.setAttribute('aria-expanded',String(open));
      hint.hidden = !(open && clipped && !full);
      if (!hint.hidden) hint.textContent = t(extra?.loading ? 'Retrieving the full name…' : 'The source only supplied a shortened title. Try Show files.');
    };
    card.updateTitle();
  }
  function resultCard(row, group, previews) {
    const card = element('article',undefined,'search-hit ' + (row.account ? 'tracker-search-result' : 'public-search-result'));
    card.dataset.index = row.account ? row.account + ':' + row.id : String(row.index);
    const tags = perks(row,true);
    const details = element('div',undefined,'result-information');
    card.resultKey = resultKey(row);
    details.append(tags);
    resultTitle(card,row,details);
    details.append(facts(row));
    card.append(details);
    const actions = element('div',undefined,'search-commands');
    card.append(actions);
    // Keep source tokens in memory only. Index alone is not a file identity.
    const retained = previews.get(card.resultKey)?.preview;
    const preview = retained || previewBox();
    card.preview = preview;
    if (!retained) preview.section.open = expanded.has(card.resultKey);
    if (row.account) trackerPreview(actions,row.account,row,preview);
    else {
      const probe = probeButton(row,details,generation,token,actions,preview);
      actions.append(probe);
    }
    if (group) {
      const see = button(t('Compare ({count})',{count:group.length}),() => compare(group),'result-compare');
      see.prepend(glyph('stack'));
      see.setAttribute('aria-haspopup','dialog');
      actions.append(see);
    }
    actions.append(addButton(row,generation,token));
    return card;
  }
  function showFileArea(section,box,actions) {
    actions.parentElement.append(box);
    box.classList.add('result-file-area');
    box.hidden = !section.open;
  }
  function scheduleExpiry() {
    clearTimeout(expiryTimer);
    const now = Date.now(), times = [];
    for (const source of state.values()) {
      if (source.rows?.length) times.push(source.rows[0].checkedAt*1000 + 270000);
      const account = accounts.get(source.id);
      if (Number.isFinite(account?.checkedAt)) {
        times.push(account.checkedAt*1000 + 90000);
        for (const e of account.globalEvents || []) times.push(Date.parse(e.endsAt));
      }
    }
    const due = times.filter(n => n > now);
    if (due.length) expiryTimer = setTimeout(() => { dialogRefresh?.(); render(); }, Math.min(300000, Math.min(...due)-now+50));
  }
  function statusUpdate() {
    const progress = byId('source-progress'), list = byId('search-source-list');
    const sources = [...state.values()].filter(s => s.active);
    const pending = sources.filter(s => s.loading).length;
    const failed = sources.filter(s => s.error).length;
    progress.hidden = !sources.length;
    const responded = sources.length - failed - pending;
    const more = sources.some(s => s.more);
    progress.querySelector('summary').textContent = [t('{count} of {total} sources ready',{count:responded,total:sources.length}),
      failed ? t('{count} failed',{count:failed}) : '', more ? t('Tracker limit reached') : ''].filter(Boolean).join(' · ');
    progress.classList.toggle('has-errors',!!failed);
    const signature = JSON.stringify(sources.map(s => [s.name,s.loading,s.error,s.count,s.more,locale()]));
    if (signature !== lastSignature) {
      lastSignature = signature;
      list.replaceChildren();
      for (const source of sources) {
        const item = element('div');
        const text = source.error || (source.loading ? t('Searching…') : t('{count} results',{count:source.count||0}));
        item.append(element('strong',source.name),element('span',text,'muted'));
        if (source.more) item.append(element('small',t('Up to 50 matches per tracker. Narrow the search for more precise results.')));
        if (source.error) item.append(button(t('Retry'),() => retry(source)));
        list.append(item);
      }
    }
    stop.hidden = !running || !token;
    return pending;
  }
  function render() {
    if (query === null) return;
    const position = readingPosition();
    const showPublic = model.includesPublic(filters,scope());
    const trackerRows = model.trackers([...state.values()].filter(s => s.active).flatMap(s => s.rows || []),filters,scope(),accounts);
    const ordered = model.order(trackerRows.concat(showPublic ? publicRows : []),filters);
    const groups = model.comparable(ordered);
    const count = trackerRows.length + (showPublic ? total : 0);
    if (offset >= count) offset = 0;
    const pending = statusUpdate();
    const knownTotal = [...state.values()].filter(s => s.active).reduce((n,s) => n + (s.count || 0),0);
    const details = [count === 1 ? t('1 result') : t('{count} results',{count})];
    if (scope() === 'all' && trackerRows.length) details.push(t('{count} from trackers',{count:trackerRows.length}));
    if (pending) details.push(t('Searching…'));
    else if (count > 50) details.push(t('Page {number}', {number:offset/50+1}));
    else if (count) details.push(t('Search complete'));
    if (!count && !pending) {
      if (!state.size && (scope() === 'private' || model.perkFilter(filters))) details.push(t('Add an account under Trackers to search private sources.'));
      else if (knownTotal && filters.minSeeders > 0) details.push(t('No matches at this minimum. Use 0 to show all.'));
      else if (knownTotal) details.push(t('No matches for these filters.'));
    }
    if (showPublic && truncated && supported) details.push(t('Only the first 10,000 results are included. Narrow your search.'));
    if (showPublic && token && !supported && publicRows.length) details.push(t('Update MediaVPN for automatic checks, file previews and sorting beyond 500 results.'));
    status.textContent = details.join(' · ');
    previous.disabled = offset === 0;
    next.disabled = offset + 50 >= count || !!pending;
    byId('search-paging').hidden = count <= 50;
    visibleRows = ordered.slice(offset,offset+50);
    const prev = document.activeElement;
    const focused = output.contains(prev) ? {key:prev.closest('article')?.resultKey,
      selector:prev.matches('.result-name-toggle')?'.result-name-toggle':prev.matches('.result-file-list')?'.result-file-list':prev.matches('summary')?'summary':prev.hasAttribute('data-probe')?'[data-probe]':prev.classList.contains('result-chip')?'.result-chip':prev.classList.contains('result-compare')?'.result-compare':'[data-search-add]'} : null;
    const nodes = visibleRows.map(row => resultCard(row,groups.get(row),position.previews));
    output.replaceChildren(...nodes);
    if (focused) nodes.find(n => n.resultKey === focused.key)?.querySelector(focused.selector)?.focus({preventScroll:true});
    position.restore();
    scheduleExpiry();
    schedule(90);
  }


  const pluginMessage = byId('plugin-message');
  function pluginStatus(message) {
    pluginMessage.hidden = !message;
    pluginMessage.textContent = message;
  }
  function plugins(rows) {
    available = rows;
    providerOptions();
    const target = byId('native-search-plugins');
    target.replaceChildren();
    for (const row of rows) {
      const label = element('label',undefined,'native-search-plugin');
      const box = element('input');
      box.type = 'checkbox';
      box.checked = row.enabled;
      box.disabled = appRole !== 'administrator';
      box.onchange = async () => {
        box.disabled = true;
        try { plugins((await api('search/plugins',{name:row.name,enabled:box.checked},'PUT')).plugins); }
        catch (error) { box.checked = !box.checked; pluginStatus(error.message); }
        finally { box.disabled = appRole !== 'administrator'; }
      };
      label.append(box,document.createTextNode((row.fullName || row.name) + ' · ' + (row.version || '')));
      target.append(label);
    }
    pluginStatus(rows.some(p => p.enabled) ? '' : t('Enable at least one search plugin.'));
  }
  async function loadPlugins(install = false) {
    try {
      let result = await api('search/plugins',install ? {} : undefined);
      if (install) {
        pluginStatus(t('Preparing qBittorrent search plugins…'));
        for (let attempt = 0; attempt < 10 && !result.plugins?.length; attempt++) {
          await new Promise(resolve => setTimeout(resolve,1000));
          result = await api('search/plugins');
        }
      }
      if (!Array.isArray(result.plugins)) throw new Error(t('Search plugins are unavailable.'));
      if (!result.plugins.length && !install) return loadPlugins(true);
      plugins(result.plugins);
    } catch (error) { pluginStatus(error.message); }
  }
  byId('native-search-setup').onclick = () => void loadPlugins(true);
  function setAccounts(rows) {
    if (!Array.isArray(rows)) return;
    accounts.clear();
    for (const a of rows) accounts.set(a.id,a);
    providerOptions();
    if (query !== null) {
      for (const source of state.values()) if (source.id && !accounts.has(source.id)) {
        state.delete(source.id);
      }
      dialogRefresh?.();
      render();
    }
  }
  async function readAccounts() {
    // The local list does not wait on a remote stats refresh.
    const rows = await api('search-accounts');
    if (!Array.isArray(rows)) throw new Error(t('Tracker account not found'));
    return rows;
  }
  let listing;
  document.querySelector('[data-view="torrent-search"]').addEventListener('click',() => {
    if (appRole === 'viewer') return;
    preferences(true);
    tools();
    listing = readAccounts().then(rows => {setAccounts(rows);return rows;},() => null);
    void refreshTrackerOverview();
    void loadPlugins();
    if (token && running) void poll();
    if (query !== null) render();
  });
  for (const node of document.querySelectorAll('[data-view]')) if (node.dataset.view !== 'torrent-search') node.addEventListener('click',() => {
    clearTimeout(timer);
    clearTimeout(queueTimer);
    priority.clear();
  });
  function reset() {
    ++generation;
    ++cycle;
    clearTimeout(timer);
    clearTimeout(queueTimer);
    clearTimeout(expiryTimer);
    if (sheet.open) sheet.close();
    state.clear();
    observations.clear();
    names.clear(); openNames.clear(); retries.clear();
    trackerManifests.clear();
    expanded.clear();
    priority.clear();
    query = null;
    token = '';
    lastSignature = undefined;
    supported = running = false;
    visibleRows = [];
    publicRows = [];
    truncated = false;
    offset = total = unfiltered = 0;
    previous.disabled = next.disabled = true;
    stop.hidden = byId('search-paging').hidden = byId('source-progress').hidden = true;
    byId('search-source-list').replaceChildren();
    byId('source-progress').open = false;
    output.replaceChildren();
  }
  globalThis.MediaSeedSearch = {setAccounts,clear() {
    reset(); accounts.clear(); available = []; listing = undefined;
    form.reset(); filters = model.defaults(); form.elements.scope.value = 'all';
    loadedScope = undefined;
    byId('native-search-plugins').replaceChildren();
    fillFields(filters); tools();
  }};
  for (const input of form.elements.scope) input.onchange = () => {
    // Switching scope never forwards the previous query to additional sources.
    reset();
    const {sort,direction,minSeeders,auto,availability} = filters;
    filters = {...model.defaults(),sort,direction,minSeeders,auto,availability};
    fillFields(filters); tools();
  };
  function change(updated) {
    const before = filters;
    const pluginChange = before.provider !== updated.provider && [before.provider,updated.provider].some(v => v.startsWith('plugin:'));
    const widening = query !== null && (model.includesPublic(updated,scope()) && !state.has('public') ||
      [...accounts.keys()].some(id => model.includesTracker(updated,scope(),id) && !state.has(id)));
    filters = updated;
    preferences(false);
    if (pluginChange || widening) {
      reset(); tools();
      status.textContent = t('Press Search to send the query to the selected sources.');
      return;
    }
    tools();
    if (query === null) return;
    offset = 0;
    priority.clear();
    if (state.has('public')) {
      const pub = state.get('public');
      pub.active = model.includesPublic(filters,scope());
      if (token && pub.active && (!model.includesPublic(before,scope()) ||
          JSON.stringify(model.nativeParams(before)) !== JSON.stringify(model.nativeParams(filters)))) {
        publicRows = []; total = 0;
        pub.loading = true;
        void poll();
      }
    }
    for (const source of state.values()) if (source.id) {
      source.active = model.includesTracker(filters,scope(),source.id);
      if (source.active && source.parameters !== trackerParams(source).toString()) void fetchTracker(source);
    }
    render();
  }
  function trackerParams(source) {
    const params = new URLSearchParams({query});
    const account = accounts.get(source.id);
    // Global or provider-specific benefits may apply even to rows with 0 %.
    const global = model.discount({account:source.id},account).endsAt;
    const bonus = account?.provider === 'nordicbytes';
    if (['0','25','50','75','100'].includes(filters.free) && !global && !(bonus && filters.free === '100')) params.set('free',filters.free);
    if (filters.double && !bonus) params.set('double','true');
    if (filters.featured) params.set('featured','true');
    if (filters.availability !== 'all') params.set('availability',filters.availability);
    return params;
  }
  async function fetchTracker(source) {
    const parameters = trackerParams(source).toString();
    source.parameters = parameters;
    source.loading = true;
    source.error = '';
    const sequence = ++source.attempt;
    try {
      const response = await api('trackers/' + encodeURIComponent(source.id) + '/search?' + parameters);
      if (!Array.isArray(response.results)) throw new Error(t('Invalid tracker search response'));
      if (state.get(source.id) !== source || source.attempt !== sequence) return;
      source.rows = response.results.map(r => ({...r,source:source.name,account:source.id,
        checkedAt:response.checkedAt ?? Date.now()/1000,canMeasure:false}));
      source.count = source.rows.length;
      source.more = response.more === true;
    } catch (error) {
      if (source.attempt === sequence) { source.error = error.message; source.rows = []; source.count = 0; }
    } finally {
      if (state.get(source.id) === source && source.attempt === sequence) {source.loading = false; render();}
    }
  }
  async function fetchAccounts(current,request) {
    const pending = {name:t('Trackers'),loading:true,active:true};
    state.set('accounts',pending);
    render();
    const rows = await request;
    if (current !== generation || state.get('accounts') !== pending) return;
    if (!rows) {
      pending.loading = false;
      pending.error = t('Tracker statistics could not be retrieved. Retrying automatically.');
      render();
      return;
    }
    state.delete('accounts');
    setAccounts(rows);
    for (const account of rows) if (model.includesTracker(filters,scope(),account.id)) {
      const source = {id:account.id,name:account.name,active:true,attempt:0,rows:[]};
      state.set(source.id,source);
      void fetchTracker(source);
    }
    render();
  }
  async function poll(more = false) {
    const source = state.get('public');
    if (!source?.active || !token) return;
    clearTimeout(timer);
    const sequence = ++cycle;
    source.loading = true;
    source.error = '';
    try {
      let start = more ? publicRows.length : 0;
      const params = new URLSearchParams({...model.nativeParams(filters),offset:start,retain:true});
      const response = await api('search/' + token + '?' + params);
      if (sequence !== cycle) return;
      if (!Array.isArray(response.results)) throw new Error(t('Search plugins are unavailable.'));
      supported = response.automatic === true;
      publicRows = start ? publicRows.concat(response.results) : response.results;
      total = response.total ?? publicRows.length;
      source.count = unfiltered = response.unfiltered ?? total;
      truncated = response.truncated;
      running = response.status === 'Running';
      source.loading = running;
      render();
      if (running && !page.hidden) timer = setTimeout(() => void poll(),1800);
    } catch (error) {
      if (sequence !== cycle) return;
      source.error = error.message;
      running = source.loading = false;
      render();
    }
  }
  let startQueue = Promise.resolve();
  function startPublic() {
    const current = generation;
    const plugin = filters.provider.startsWith('plugin:') ? filters.provider.slice(7) : 'enabled';
    const source = {name:plugin === 'enabled' ? t('Public') : plugin,active:true,loading:true};
    state.set('public',source);
    render();
    // qBittorrent keeps one owned job per session. Serialize starts in submit order.
    startQueue = startQueue.then(async () => {
      if (generation !== current || source !== state.get('public')) return;
      try {
        const result = await api('search',{query,plugin});
        if (generation !== current || source !== state.get('public')) return;
        if (!result.token) throw new Error(t('Search plugins are unavailable.'));
        token = result.token;
        void poll();
      } catch (error) {
        if (generation !== current) return;
        source.error = error.message;
        source.loading = false;
        render();
      }
    });
  }
  function retry(source) {
    if (source.id) { void fetchTracker(source); render(); }
    else if (source === state.get('accounts')) void fetchAccounts(generation,readAccounts().catch(() => null));
    else if (source === state.get('public')) {
      publicRows = []; token = ''; total = 0; offset = 0;
      startPublic();
    }
  }
  form.onsubmit = event => {
    event.preventDefault();
    if (appRole === 'viewer') return;
    const keyword = form.elements.query.value.trim();
    if (model.includesPublic(filters,scope()) && keyword.length < 2) {status.textContent = t('Enter at least two characters.');return;}
    reset();
    query = keyword;
    if (model.includesPublic(filters,scope())) startPublic();
    if (scope() !== 'public' && !filters.provider.startsWith('plugin:')) {
      void fetchAccounts(generation,listing || readAccounts().catch(() => null));
      listing = undefined;
    }
    render();
  };
  stop.onclick = async () => {
    const current = generation;
    stop.disabled = true;
    try {
      await api('search/' + token + '/stop',{});
      if (current === generation) await poll();
    } catch (error) { if (current === generation) notify(error); }
    finally { stop.disabled = false; }
  };
  function navigate(step) {
    offset = Math.max(0,offset+step);
    priority.clear();
    if (state.get('public')?.active && publicRows.length < total && offset+50 > publicRows.length) void poll(true);
    else render();
    byId('public-search-status').scrollIntoView({block:'center'});
  }
  previous.onclick = () => navigate(-50);
  next.onclick = () => navigate(50);
  new MutationObserver(() => {tools(); if (query !== null) render();}).observe(document.documentElement,{attributes:true,attributeFilter:['lang']});
  tools();

  document.querySelector('#reset-torrent-filters').addEventListener('click', () => {
    document.querySelector('#search').value = '';
    document.querySelector('#filter').value = 'all';
    document.querySelector('#source-filter').value = 'all';
    document.querySelector('#tracker-filter').value = '';
    torrentPage = 1; renderTorrents();
  });
})();
