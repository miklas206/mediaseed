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
  const observations = new Map();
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

  function probeButton(row, details, current, search) {
    const key = JSON.stringify([search, row.index, row.name, row.source, row.size]);
    const result = element('div', undefined, 'search-measurement');
    result.setAttribute('role','status');
    result.setAttribute('aria-live','polite');
    details.append(result);
    const button = command(t('Check availability'), async () => {
      if (current !== generation || observations.get(key)?.status === 'checking') return;
      observations.set(key,{status:'checking'});
      render();
      try {
        const measured = await api('search/' + search + '/probe?index=' + row.index, {});
        if (search === token) observations.set(key,measured);
      } catch (error) {
        observations.delete(key);
        if (current === generation) notify(new Error(t(error.message)));
      } finally {
        if (search === token) output.querySelectorAll('.public-search-result').forEach(card => card.updateMeasurement?.());
      }
    });
    function render() {
      const measured = observations.get(key);
      button.textContent = measured?.status === 'checking' ? t('Checking…') : measured ? t('Check again') : t('Check availability');
      button.disabled = measured?.status === 'checking';
      button.setAttribute('aria-label', button.textContent + ' · ' + row.name);
      showMeasurement(result,measured);
    }
    button.dataset.probe = String(row.index);
    details.parentNode.updateMeasurement = render;
    render();
    return button;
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
    status.textContent = result.plugins.some(row => row.enabled) ? t('Ready to search with qBittorrent.') : t('Enable at least one search plugin.');
  }
  document.querySelector('#native-search-setup').onclick = async () => { try { await loadPlugins(true); } catch (error) { status.textContent = error.message; } };
  document.querySelector('[data-view="torrent-search"]').addEventListener('click', () => {
    void loadSources('trackers').catch(notify);
    void loadPlugins().catch(error => {status.textContent = error.message;});
    if (token && running) void poll(generation);
  });
  for (const button of document.querySelectorAll('[data-view]')) if (button.dataset.view !== 'torrent-search') button.addEventListener('click', () => clearTimeout(timer));
  async function poll(current) {
    clearTimeout(timer);
    try {
      const response = await api(`search/${token}?offset=${offset}`);
      if (current !== generation) return;
      running = response.status === 'Running'; stop.disabled = !running;
      previous.disabled = offset === 0; next.disabled = offset + 50 >= response.total;
      status.textContent = [response.total === 1 ? t('1 result') : t('{count} results', {count:response.total}),
        running ? t('Searching…') : t('Search complete'), t('Page {number}', {number:Math.floor(offset / 50) + 1})].join(' · ');
      output.replaceChildren();
      for (const row of response.results) {
        const card = element('article', undefined, 'public-search-result');
        const details = element('div');
        details.append(element('strong', row.name), element('p', `${row.source} · ${typeof row.size === 'number' ? bytes(row.size) : t('Size unknown')} · ${typeof row.seeders === 'number' && row.seeders >= 0 ? t('Reported seeders · {count}',{count:row.seeders}) : t('Seeder count unknown')}`, 'muted'));
        card.append(details);
        const actions = element('div', undefined, 'search-commands');
        const search = token;
        const check = probeButton(row, details, current, search);
        const add = command(t('Add torrent'), async () => {
          if (addingTorrent || document.querySelector('dialog[open]')) return;
          add.disabled = true;
          try {
            const prepared = await api(`search/${search}/prepare?index=${row.index}`, {});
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
      if (running && !page.hidden) timer = setTimeout(() => void poll(current), 1800);
    } catch (error) { if (current === generation) {status.textContent = error.message; stop.disabled = true;} }
  }
  form.addEventListener('submit', async event => {
    event.preventDefault(); clearTimeout(timer); observations.clear(); token = ''; const current = ++generation;
    const button = form.querySelector('button'); button.disabled = true; output.replaceChildren(); status.textContent = t('Starting qBittorrent search…');
    try {
      const result = await api('search', {query: form.elements.namedItem('query').value, plugin: selector.value});
      if (current !== generation) return;
      token = result.token; offset = 0; await poll(current);
    } catch (error) { status.textContent = error.message; }
    finally { button.disabled = false; }
  });
  stop.onclick = async () => { stop.disabled = true; try { await api(`search/${token}/stop`, {}); await poll(generation); } catch (error) { status.textContent = error.message; } };
  previous.onclick = () => {offset = Math.max(0, offset - 50); void poll(++generation);};
  next.onclick = () => {offset += 50; void poll(++generation);};
  document.querySelector('#reset-torrent-filters').addEventListener('click', () => {
    document.querySelector('#search').value = '';
    document.querySelector('#filter').value = 'all';
    document.querySelector('#source-filter').value = 'all';
    document.querySelector('#tracker-filter').value = '';
    torrentPage = 1; renderTorrents();
  });
})();
