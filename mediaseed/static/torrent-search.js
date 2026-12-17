/* Native qBittorrent jobs, plugins and metadata; guarded add dialog stays shared. */
(() => {
  const page = document.querySelector('#torrent-search');
  page.append(document.querySelector('.tracker-search-card'));
  const form = document.querySelector('#public-search-form');
  const output = document.querySelector('#public-search-results');
  const status = document.querySelector('#public-search-status');
  const stop = document.querySelector('#native-search-stop');
  const previous = document.querySelector('#native-search-previous'), next = document.querySelector('#native-search-next');
  let generation = 0, token = '', offset = 0, timer, running = false;
  const selector = form.elements.namedItem('plugin');
  const observations = new Map(), expanded = new Set(), priority = new Set();
  const auto = document.querySelector('#native-search-auto');
  const minimum = document.querySelector('#native-search-min');
  let visibleRows = [], supported = false, measuring = false, queueTimer, applyTimer;
  let loadedScope, cycle = 0;
  const setting = (prefix, type) => document.querySelector('#' + prefix + '-search-' + type);
  const filters = prefix => ({sort:setting(prefix, 'sort').value, direction:setting(prefix, 'direction').value,
    minSeeders: Number(setting(prefix, 'min').value) || 0});
  function validMinimum(input) {
    return input.value !== '' && input.validity.valid && Number.isInteger(input.valueAsNumber);
  }
  const narrow = matchMedia('(max-width:760px)');
  function filterPanel(prefix) {
    const toggle = document.getElementById(prefix + '-filter-toggle');
    const sections = toggle.getAttribute('aria-controls').split(' ').map(id => document.getElementById(id));
    const input = setting(prefix, 'min');
    const additional = Array.from(toggle.form?.querySelectorAll('#tracker-query-filters select') || []);
    function summary() {
      const {direction, minSeeders} = filters(prefix);
      const order = setting(prefix,'sort').selectedOptions[0].textContent;
      const min = validMinimum(input) ? minSeeders : '—';
      const count = additional.filter(select => select.selectedIndex > 0).length;
      const label = t('Filters') + (count ? ' (' + count + ')' : '');
      const suffix = order + (direction === 'asc' ? ' ↑' : ' ↓') + ' · ' + t('Min. {count}', {count:min});
      toggle.querySelector('span').textContent = label;
      toggle.querySelector('small').textContent = suffix;
      toggle.setAttribute('aria-label', [label, order, setting(prefix,'direction').selectedOptions[0].textContent,
        t('Minimum seeders') + ' ' + min].join(' · '));
    }
    function show(open) {
      toggle.hidden = !narrow.matches;
      toggle.setAttribute('aria-expanded', String(open));
      for (const section of sections) section.hidden = narrow.matches && !open;
      summary();
    }
    toggle.onclick = () => show(sections[0].hidden);
    for (const section of sections) {
      section.addEventListener('input', summary);
      section.addEventListener('keydown', event => {
        if (event.key === 'Escape' && narrow.matches) {
          show(false);
          toggle.focus();
        }
      });
    }
    narrow.addEventListener('change', () => show(sections.some(section => section.contains(document.activeElement))));
    new MutationObserver(summary).observe(document.documentElement, {attributes:true, attributeFilter:['lang']});
    show(false);
    return {show, summary};
  }
  const nativePanel = filterPanel('native');
  filterPanel('tracker');

  function rememberFilters(load) {
    const scope = typeof signedInScope === 'string' && signedInScope ? signedInScope : null;
    if (!scope) return;
    const name = 'mediaseed.search.v1.' + scope;
    try {
      if (!load) {
        localStorage.setItem(name, JSON.stringify({...filters('native'), auto:auto.checked}));
        return;
      }
      if (loadedScope === scope) return;
      const saved = JSON.parse(localStorage.getItem(name) || '{}');
      loadedScope = scope;
      for (const type of ['sort', 'direction']) {
        const control = setting('native', type);
        control.value = [...control.options].some(o => o.value === saved[type]) ? saved[type] : control.options[0].value;
      }
      minimum.value = Number.isInteger(saved.minSeeders) && saved.minSeeders >= 0 && saved.minSeeders <= 9999999 ? saved.minSeeders : 1;
      auto.checked = saved.auto !== false;
    } catch { /* Optional display preferences. Never store queries or results. */ }
  }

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
    section.append(head, box);
    return {section, head, box};
  }
  globalThis.MediaSeedSearch = {
    trackerRows(rows) {
      const {sort,direction,minSeeders} = filters('tracker');
      const available = document.querySelector('#tracker-search [name=availability]').value;
      const shown = rows.filter(row => available === 'dead' || !minSeeders || row.seeders >= minSeeders);
      const known = shown.filter(row => row[sort] != null);
      const order = direction === 'asc' ? 1 : -1;
      known.sort((a,b) => order * (sort === 'name' ? a.name.localeCompare(b.name, locale(), {numeric:true}) : a[sort] - b[sort]));
      return known.concat(shown.filter(row => row[sort] == null));
    },
    trackerPreview(item, account, row) {
      if (appRole === 'viewer') return;
      const {section,head,box} = previewBox();
      head.title = t('Open the list to retrieve metadata from this tracker.');
      let loading = false, loaded = false;
      section.ontoggle = async () => {
        if (!section.open || loading || loaded) return;
        loading = true;
        paintFiles(box, {status:'checking'});
        try {
          const info = await api('trackers/' + encodeURIComponent(account) + '/torrents/' + encodeURIComponent(row.id) + '/files', {});
          if (!section.isConnected) return;
          paintFiles(box, info);
          loaded = true;
          if (info.fileCount) head.textContent = t('Show files ({count})', {count:info.fileCount});
        } catch (error) {
          paintFiles(box, null);
          if (section.isConnected) notify(error);
        } finally { loading = false; }
      };
      item.append(section);
    },
  };
  const trackedAvailability = document.querySelector('#tracker-search [name=availability]');
  trackedAvailability?.addEventListener('change', () => {
    const min = setting('tracker', 'min');
    min.disabled = trackedAvailability.value === 'dead';
    min.value = min.disabled ? 0 : 1;
    min.dispatchEvent(new Event('input',{bubbles:true}));
  });

  function keyOf(row) {
    return JSON.stringify([token, row.index, row.key || row.name, row.source, row.size]);
  }
  function repaint() {
    for (const card of output.children) card.updateMeasurement?.();
  }
  function schedule(delay = 0) {
    clearTimeout(queueTimer);
    if (!token || page.hidden || document.hidden || !supported || measuring || appRole === 'viewer') return;
    queueTimer = setTimeout(() => void measure(), delay);
  }
  function storeMeasurement(key, value) {
    if (observations.size >= 100 && !observations.has(key)) {
      const evict = [...observations.keys()].find(k => !visibleRows.some(r => keyOf(r) === k));
      if (evict) { observations.delete(evict); expanded.delete(evict); }
    }
    observations.set(key, value);
  }
  async function measure() {
    if (measuring || !token || !supported || page.hidden || document.hidden) return;
    const search = token;
    const eligible = visibleRows.filter(row => row.canMeasure && (priority.has(keyOf(row)) ||
      (auto.checked && !observations.has(keyOf(row)))));
    eligible.sort((a,b) => Number(priority.has(keyOf(b))) - Number(priority.has(keyOf(a))));
    const batch = eligible.slice(0,6).map(row => ({row,key:keyOf(row)}));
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
      schedule(300);
    }
  }
  document.addEventListener('visibilitychange', () => {
    if (document.hidden) clearTimeout(queueTimer);
    else schedule();
  });
  function probeButton(row, details, current, search) {
    const key = keyOf(row);
    const result = element('div', undefined, 'search-measurement');
    result.setAttribute('role','status');
    result.setAttribute('aria-live','polite');
    details.append(result);
    const {section,head,box} = previewBox();
    if (supported && row.canMeasure) details.append(section);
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
    section.open = expanded.has(key);
    section.ontoggle = () => {
      if (!section.isConnected) return;
      if (section.open) {
        expanded.add(key);
        if (!observations.has(key)) void request();
        else paintFiles(box, observations.get(key));
      } else {
        expanded.delete(key);
        box.replaceChildren();
      }
    };
    const button = element('button');
    button.type = 'button';
    button.onclick = request;
    let last;
    function render() {
      const measured = observations.get(key);
      const waiting = !measured && supported && row.canMeasure && (auto.checked || priority.has(key));
      button.hidden = supported && !row.canMeasure;
      button.textContent = measured?.status === 'checking' ? t('Checking…') : measured ? t('Check again') : t('Check availability');
      button.disabled = measured?.status === 'checking' || priority.has(key);
      button.setAttribute('aria-label', button.textContent + ' · ' + row.name);
      const identity = measured || (waiting ? 'waiting' : 'idle');
      if (last === identity) return;
      last = identity;
      head.textContent = measured?.fileCount ? t('Show files ({count})',{count:measured.fileCount}) : t('Show files');
      if (section.open) paintFiles(box, measured || {status:'queued'});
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
      busy: t('Another check is running. Try again shortly.'),
      metadata: t('The source did not return verifiable metadata.'),
      timeout: t('No response in time. You can still add the torrent.'),
      unavailable: t('Check your VPN connection and try again.'),
    };
    const label = observation.status === 'seeder' ? t('100% available · {count} connected seeders', {count: observation.seeds})
      : observation.status === 'complete' ? t('All pieces observed')
      : observation.status === 'partial' ? t('{percent}% of pieces observed', {percent: observation.percent})
      : t('Unknown');
    const when = new Date(observation.checkedAt * 1000).toLocaleTimeString(locale());
    const seconds = (observation.durationMs / 1000).toLocaleString(locale(), {maximumFractionDigits:1, minimumFractionDigits:1});
    container.append(element('strong', label), element('span', t('Checked at {time} in {seconds} s', {time:when, seconds}), 'muted'));
    if (observation.status === 'unknown') container.append(element('span', reasons[observation.reason] || reasons.unavailable));
  }

  function plugins(rows) {
    const selected = selector.value;
    selector.replaceChildren(new Option(t('All enabled plugins'), 'enabled'));
    const target = document.querySelector('#native-search-plugins'); target.replaceChildren();
    for (const row of rows) {
      if (row.enabled) selector.append(new Option(row.fullName || row.name, row.name));
      const label = element('label', undefined, 'native-search-plugin');
      const box = document.createElement('input'); box.type = 'checkbox'; box.checked = row.enabled; box.disabled = appRole !== 'administrator';
      box.onchange = async () => { box.disabled = true; try { plugins((await api('search/plugins', {name: row.name, enabled: box.checked}, 'PUT')).plugins); } catch (error) { box.checked = !box.checked; status.textContent = error.message; } finally { box.disabled = appRole !== 'administrator'; } };
      label.append(box, document.createTextNode((row.fullName || row.name) + ' · ' + (row.version || ''))); target.append(label);
    }
    if ([...selector.options].some(option => option.value === selected)) selector.value = selected;
  }
  async function loadPlugins(install = false) {
    let result = await api('search/plugins', install ? {} : undefined);
    if (install) {
      status.textContent = t('Preparing qBittorrent search plugins…');
      for (let attempt = 0; attempt < 10 && !result.plugins?.length; attempt++) {
        await new Promise(resolve => setTimeout(resolve, 1000));
        result = await api('search/plugins');
      }
    }
    if (!Array.isArray(result.plugins)) throw new Error(t('Search plugins are unavailable.'));
    if (!result.plugins.length && !install) return loadPlugins(true);
    plugins(result.plugins);
    if (!token) status.textContent = result.plugins.some(row => row.enabled) ? t('Ready to search with qBittorrent.') : t('Enable at least one search plugin.');
  }
  document.querySelector('#native-search-setup').onclick = async () => { try { await loadPlugins(true); } catch (error) { status.textContent = error.message; } };
  document.querySelector('[data-view="torrent-search"]').addEventListener('click', () => {
    rememberFilters(true);
    nativePanel.summary();
    schedule();
    void loadSources('trackers').catch(notify);
    void loadPlugins().catch(error => {status.textContent = error.message;});
    if (token && running) void poll(generation);
  });
  for (const button of document.querySelectorAll('[data-view]')) if (button.dataset.view !== 'torrent-search') button.addEventListener('click', () => {
    clearTimeout(timer); clearTimeout(queueTimer); priority.clear();
  });
  document.querySelector('#native-result-filters').addEventListener('input', event => {
    if (event.target === auto) {
      rememberFilters(false);
      if (!auto.checked) { clearTimeout(queueTimer); priority.clear(); }
      repaint(); schedule();
      return;
    }
    clearTimeout(applyTimer);
    if (!validMinimum(minimum)) {
      status.textContent = t('Enter a whole number between 0 and 9999999.');
      return;
    }
    rememberFilters(false);
    if (!token) return;
    clearTimeout(timer); clearTimeout(queueTimer);
    offset = 0;
    const current = ++generation;
    visibleRows = [];
    priority.clear();
    applyTimer = setTimeout(() => { if (current === generation) void poll(current); }, event.target === minimum ? 230 : 0);
  });
  async function poll(current) {
    clearTimeout(timer);
    try {
      const sequence = ++cycle;
      const params = new URLSearchParams({offset,...filters('native')});
      const response = await api('search/' + token + '?' + params);
      if (current !== generation || cycle !== sequence) return;
      supported = response.automatic === true;
      visibleRows = response.results;
      if (offset > 0 && response.total <= offset) {
        offset = 0; return poll(++generation);
      }
      running = response.status === 'Running'; stop.disabled = !running; stop.parentElement.hidden = !running;
      previous.disabled = offset === 0; next.disabled = offset + 50 >= response.total;
      const count = response.unfiltered > response.total && !response.truncated
        ? t('{shown} of {total} results',{shown:response.total,total:response.unfiltered})
        : response.total === 1 ? t('1 result') : t('{count} results', {count:response.total});
      status.textContent = [count, running ? t('Searching…') : t('Search complete'),
        t('Page {number}', {number:Math.floor(offset / 50) + 1})].join(' · ');
      if (!response.total && response.unfiltered > 0) status.textContent += ' · ' + t('No matches at this minimum. Use 0 to show all.');
      if (response.truncated && supported) status.textContent += ' · ' + t('Only the first 10,000 results are included. Narrow your search.');
      if (response.automatic === false) status.textContent += ' · ' + t('Update MediaVPN for automatic checks, file previews and sorting beyond 500 results.');
      const active = document.activeElement;
      const focused = output.contains(active) ? {index:active.closest('article')?.dataset.index,
        selector:active.matches('summary')?'summary':active.hasAttribute('data-probe')?'[data-probe]':'[data-search-add]'} : null;
      output.replaceChildren();
      for (const row of response.results) {
        const card = element('article', undefined, 'public-search-result');
        card.dataset.index = String(row.index);
        const details = element('div', undefined, 'result-information');
        details.append(element('strong', row.name), element('p', `${row.source} · ${typeof row.size === 'number' ? bytes(row.size) : t('Size unknown')} · ${typeof row.seeders === 'number' && row.seeders >= 0 ? t('Reported seeders · {count}',{count:row.seeders}) : t('Seeder count unknown')}`, 'muted'));
        if (typeof row.leechers === 'number' && row.leechers >= 0)
          details.lastChild.append(document.createTextNode(' · ' + t('{count} leechers', {count:row.leechers})));
        card.append(details);
        const actions = element('div', undefined, 'search-commands');
        const search = token;
        const check = probeButton(row, details, current, search);
        const add = command(t('Add torrent'), async () => {
          if (addingTorrent || document.querySelector('dialog[open]')) return;
          add.disabled = true;
          try {
            const prepared = await api('search/' + search + '/prepare?' + new URLSearchParams({index:row.index,...(row.key ? {key:row.key} : {})}), {});
            if (current !== generation || token !== search) return;
            if (addingTorrent || document.querySelector('dialog[open]')) throw new Error(t('Finish the open dialog first.'));
            retryAddDraft = false; openAdd();
            if (prepared.magnet) {
              const mode = addForm.querySelector('[name=mode][value=magnet]');
              mode.checked = true; mode.dispatchEvent(new Event('change', {bubbles:true}));
              const input = document.querySelector('#add-magnet'); input.value = prepared.magnet;
              input.dispatchEvent(new Event('input', {bubbles:true}));
            } else {
              const data = Uint8Array.from(atob(prepared.base64), char => char.charCodeAt(0));
              const mode = addForm.querySelector('[name=mode][value=file]');
              mode.checked = true; mode.dispatchEvent(new Event('change', {bubbles:true}));
              selectTorrentFiles([new File([data], prepared.name, {type:'application/x-bittorrent', lastModified:0})]);
            }
          } catch (error) { notify(error); }
          finally { add.disabled = false; }
        });
        add.dataset.searchAdd = String(row.index);
        actions.append(check,add); card.append(actions); output.append(card);
      }
      if (focused && focused.index) output.querySelector('article[data-index="' + focused.index + '"] ' + focused.selector)?.focus({preventScroll:true});
      schedule(90);
      if (running && !page.hidden) timer = setTimeout(() => void poll(current), 1800);
    } catch (error) { if (current === generation) {status.textContent = error.message; stop.disabled = true;} }
  }
  form.addEventListener('submit', async event => {
    event.preventDefault();
    if (!validMinimum(minimum)) {
      status.textContent = t('Enter a whole number between 0 and 9999999.');
      nativePanel.show(true);
      minimum.focus();
      return;
    }
    clearTimeout(timer); clearTimeout(queueTimer); clearTimeout(applyTimer);
    expanded.clear(); priority.clear(); visibleRows = []; supported = false;
    previous.disabled = next.disabled = stop.disabled = true;
    observations.clear(); token = ''; const current = ++generation;
    const button = form.querySelector('button'); button.disabled = true; output.replaceChildren(); status.textContent = t('Starting qBittorrent search…');
    try {
      const result = await api('search', {query: form.elements.namedItem('query').value, plugin: selector.value});
      if (current !== generation) return;
      token = result.token; offset = 0; await poll(current);
    } catch (error) { status.textContent = error.message; }
    finally { button.disabled = false; }
  });
  stop.onclick = async () => { stop.disabled = true; try { await api(`search/${token}/stop`, {}); await poll(generation); } catch (error) { status.textContent = error.message; } };
  previous.onclick = () => {visibleRows = []; priority.clear(); offset = Math.max(0, offset - 50); void poll(++generation);};
  next.onclick = () => {visibleRows = []; priority.clear(); offset += 50; void poll(++generation);};
  document.querySelector('#reset-torrent-filters').addEventListener('click', () => {
    document.querySelector('#search').value = '';
    document.querySelector('#filter').value = 'all';
    document.querySelector('#source-filter').value = 'all';
    document.querySelector('#tracker-filter').value = '';
    torrentPage = 1; renderTorrents();
  });
})();
