// One budget for RSS intake. Editing a ceiling never edits a feed or starts a torrent.
(() => {
  const panel = document.querySelector('#rss-budget');
  if (!panel) return;
  const field = name => panel.querySelector('[data-budget="' + name + '"]');
  const form = field('form');
  const amount = field('amount');
  const unit = field('unit');
  let request = 0, editing = false, current, saving = false, loading = false;
  const units = { B: 1, MiB: 1024 ** 2, GiB: 1024 ** 3, TiB: 1024 ** 4 };
  const display = value => {
    if (!Number.isSafeInteger(value)) return '—';
    const scale = ['TiB', 'GiB', 'MiB'].find(k => value >= units[k]) || 'B';
    return (value / units[scale]).toLocaleString(locale(), {maximumFractionDigits: 2}) + ' ' + scale;
  };
  function render(status) {
    const active = Number.isSafeInteger(status.limitBytes);
    const valid = active && status.state !== 'unavailable' && Number.isSafeInteger(status.usedBytes);
    current = status;
    panel.hidden = false;
    field('change').hidden = appRole !== 'administrator' || editing;
    field('change').textContent = t(active ? 'Change limit' : 'Set limit');
    field('metrics').hidden = !active;
    field('meter').hidden = !valid;
    field('limit').textContent = display(status.limitBytes);
    field('used').textContent = display(status.usedBytes);
    field('reserved').textContent = display(status.reservedBytes);
    field('free').textContent = display(status.availableBytes);
    field('state').textContent = t(!active ? 'No limit' : !valid ? 'Check storage' : status.state === 'full' ? 'Budget full' : 'Active');
    field('state').dataset.warning = String(active && (!valid || status.state === 'full'));
    field('note').textContent = t(!active ? 'Set one limit for temporary downloads across all feeds.' :
      !valid ? 'New RSS jobs are waiting. Check the VPN, storage access and torrent sizes. Existing jobs continue.' :
      'Includes temporary files and remaining downloads, including paused jobs. Completed library files are excluded.');
    field('pending').hidden = !status.pending;
    if (status.pending) field('pending').textContent = t('Space stays reserved until the client confirms the transfer.');
    if (valid) {
      const used = Math.min(100, status.usedBytes * 100 / status.limitBytes);
      const held = Math.min(100 - used, status.reservedBytes * 100 / status.limitBytes);
      field('used-bar').style.width = used + '%';
      field('held-bar').style.width = held + '%';
    }
    const waiting = field('waiting');
    waiting.hidden = !status.waiting?.length;
    const items = (status.waiting || []).map(row => {
      const item = element('li');
      const why = row.reason === 'retry' ? t('Space available. Checking again shortly.') : ['space','disk_space'].includes(row.reason) && Number.isSafeInteger(row.missingBytes)
        ? t(row.reason === 'disk_space' ? 'Destination needs {count} more bytes' : 'Missing {count} bytes', {count: row.missingBytes.toLocaleString(locale())})
        : t(row.reason === 'unknown_size' ? 'Size unknown' : 'Waiting for verified RSS space');
      item.append(element('span', row.feed + ' · ' + row.title), element('strong', why));
      return item;
    });
    field('items').replaceChildren(...items);
    field('more').textContent = status.waitingCount > items.length
      ? t('Showing {count} of {total}', {count:items.length, total:status.waitingCount}) : '';
  }
  async function load() {
    if (saving || loading || document.querySelector('#feeds').hidden) return;
    loading = true;
    const id = ++request;
    try {
      const result = await api('rss-budget');
      if (id === request && result && !Array.isArray(result)) render(result);
    } catch (error) {
      if (id === request) {
        field('state').textContent = t('Status unavailable');
        field('note').textContent = t('Reopen RSS to check the space budget.');
        field('change').hidden = true;
        panel.hidden = false;
        for (const key of ['meter','metrics','waiting','pending']) field(key).hidden = true;
      }
    } finally { loading = false; }
  }
  function edit(open) {
    editing = open;
    form.hidden = !open;
    field('change').hidden = open || appRole !== 'administrator';
    if (!open) { field('change').focus(); return; }
    const saved = current?.limitBytes;
    const chosen = saved ? ['TiB','GiB','MiB','B'].find(k => saved % units[k] === 0) : 'GiB';
    unit.value = chosen;
    amount.value = saved ? String(saved / units[chosen]) : '';
    field('disable').hidden = !saved;
    amount.focus();
  }
  async function save(limitBytes) {
    if (saving || appRole !== 'administrator') return;
    ++request;
    saving = true;
    for (const control of form.elements) control.disabled = true;
    try {
      const result = await api('rss-budget', {limitBytes}, 'PUT');
      edit(false);
      render(result);
      showNotification(t('RSS space budget saved. Feed choices are unchanged.'), 'success');
    } catch (error) {
      notify(error);
    } finally {
      saving = false;
      for (const control of form.elements) control.disabled = false;
    }
  }
  field('change').onclick = () => edit(true);
  field('cancel').onclick = () => edit(false);
  field('disable').onclick = () => save(null);
  form.onsubmit = event => {
    event.preventDefault();
    const text = amount.value.trim().replace(',', '.');
    const limit = Math.round(Number(text) * units[unit.value]);
    if (!/^\d+(?:\.\d{1,6})?$/.test(text) || !Number.isSafeInteger(limit) || limit < 1 ||
        (unit.value === 'B' && !Number.isInteger(Number(text)))) {
      amount.focus();
      showNotification(t('Enter a positive size. Use whole numbers for bytes.'));
      return;
    }
    void save(limit);
  };
  globalThis.MediaSeedBudget = { load };
})();
