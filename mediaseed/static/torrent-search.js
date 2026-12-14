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
  function plugins(rows) {
    const selected = selector.value;
    selector.replaceChildren(new Option('Alle aktiverede plugins', 'enabled'));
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
      status.textContent = 'Klargør qBittorrents søgeplugins…';
      for (let attempt = 0; attempt < 10 && !result.plugins?.length; attempt++) {
        await new Promise(resolve => setTimeout(resolve, 1000));
        result = await api('search/plugins');
      }
    }
    if (!Array.isArray(result.plugins)) throw new Error('Søgeplugins er ikke tilgængelige.');
    if (!result.plugins.length && !install) return loadPlugins(true);
    plugins(result.plugins);
    status.textContent = result.plugins.some(row => row.enabled) ? 'Klar til at søge med qBittorrent.' : 'Aktivér mindst ét søgeplugin.';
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
      status.textContent = `${response.total} resultater · ${running ? 'Søger…' : 'Søgning afsluttet'} · Side ${Math.floor(offset / 50) + 1}`;
      output.replaceChildren();
      for (const row of response.results) {
        const card = element('article', undefined, 'public-search-result');
        const details = element('div');
        details.append(element('strong', row.name), element('p', `${row.source} · ${typeof row.size === 'number' ? bytes(row.size) : 'Størrelse ikke oplyst'} · ${typeof row.seeders === 'number' ? row.seeders + ' seedere' : 'Seedertal ikke oplyst'}`, 'muted'));
        const add = command('Tilføj torrent', async () => {
          if (addingTorrent || document.querySelector('dialog[open]')) return;
          add.disabled = true;
          try {
            const prepared = await api(`search/${token}/prepare?index=${row.index}`, {});
            if (addingTorrent || document.querySelector('dialog[open]')) throw new Error('Afslut den åbne dialog først.');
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
        card.append(details, add); output.append(card);
      }
      if (running && !page.hidden) timer = setTimeout(() => void poll(current), 1800);
    } catch (error) { if (current === generation) {status.textContent = error.message; stop.disabled = true;} }
  }
  form.addEventListener('submit', async event => {
    event.preventDefault(); clearTimeout(timer); const current = ++generation;
    const button = form.querySelector('button'); button.disabled = true; output.replaceChildren(); status.textContent = 'Starter qBittorrent-søgning…';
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
