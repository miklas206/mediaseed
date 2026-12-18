/* Labels and artwork are presentational. Only original IDs go to the server. */
window.MediaSeedFilms = (() => {
  function name(info, fallback) {
    if (!info?.displayTitle) return fallback;
    return info.displayTitle + (info.releaseYear ? ' (' + info.releaseYear + ')' : '');
  }

  function art(info) {
    const holder = element('span', undefined, 'cv-cover');
    holder.setAttribute('aria-hidden', 'true');
    const order = info.position ? String(info.position).padStart(2, '0') : '';
    holder.append(element('span', order || (info.displayTitle || '').slice(0, 1).toUpperCase()));
    if (info.cover && /^\/api\/covers\/(?:[a-f0-9]{40}|[a-f0-9]{64})$/.test(info.cover)) {
      const image = element('img');
      image.alt = '';
      image.width = 52;
      image.height = 78;
      image.loading = 'lazy';
      image.decoding = 'async';
      image.onerror = () => image.remove();
      image.src = info.cover;
      holder.append(image);
    }
    return holder;
  }

  function label(info, fallback, runtime = '') {
    if (!info?.displayTitle) return element('strong', fallback);
    const group = element('span', undefined, 'cv-film'),
      words = element('span', undefined, 'cv-film-copy'),
      title = element('strong', info.displayTitle);
    const facts = element('span', undefined, 'cv-film-facts');
    if (info.releaseYear) facts.append(element('span', String(info.releaseYear), 'cv-year'));
    if (info.count > 1)
      facts.append(element('span', t('{position} of {total}', { position: info.position, total: info.count }), 'cv-number'));
    if (runtime) facts.append(element('span', runtime));
    words.append(title);
    if (facts.childElementCount) words.append(facts);
    if (info.variant) words.append(element('span', info.variant, 'cv-variant'));
    group.append(art(info), words);
    return group;
  }

  function credit(parent, info) {
    if (info?.cover_source !== 'TMDB' || !/^https:\/\/www\.themoviedb\.org\/(?:movie|tv)\/[1-9]\d*$/.test(info.cover_link)) return;
    const link = element('a', t('View on TMDB ↗'), 'cv-tmdb-link');
    link.href = info.cover_link;
    link.target = '_blank';
    link.rel = 'noopener noreferrer';
    parent.append(link);
  }

  function compare(a, b) {
    return (a.film?.releaseYear || 9999) - (b.film?.releaseYear || 9999) ||
      (a.film?.position || 0) - (b.film?.position || 0) ||
      String(a.film?.displayTitle || a.title).localeCompare(b.film?.displayTitle || b.title, locale(), { numeric: true }) ||
      a.index - b.index;
  }

  function ordered(rows, order = 'pack') {
    // All members of a download stay together even when their savings differ.
    if (order === 'saving') return rows.sort((a, b) => b.savingBytes - a.savingBytes);
    if (order === 'year') return rows.sort(compare);
    if (order === 'title')
      return rows.sort((a, b) => name(a.film, a.title).localeCompare(name(b.film, b.title), locale(), { numeric: true }));
    const groups = new Map();
    for (const row of rows) {
      if (!groups.has(row.hash)) groups.set(row.hash, []);
      groups.get(row.hash).push(row);
    }
    return [...groups.values()].flatMap((group) => group.sort(compare));
  }

  function matches(row, query) {
    if (!query) return true;
    const wanted = [row.title, row.name, row.film?.displayTitle, row.film?.releaseYear,
      ...(row.filmOrder || []).map((film) => name(film, ''))].join(' ').toLocaleLowerCase();
    const clean = (s) => s.replace(/[()._:·\s-]+/g, ' ').trim();
    return wanted.includes(query) || clean(wanted).includes(clean(query));
  }
  return { name, label, art, credit, ordered, matches };
})();


/* Video copies have their own destination. Original torrent controls stay separate. */
(() => {
  const {
    field,
    dialogHeader,
    saveLocation,
    tagInput,
    footer,
    notice,
    destinationNotice,
    feedback: report,
  } = MediaSeedConversionOptions;
  const text = (en, da) => (locale().startsWith('da') ? da : en);
  let dialog;
  const button = (en, da, action) => {
    const b = command(text(en, da), action);
    b.type = 'button';
    return b;
  };
  async function history() {
    if (dialog?.open) dialog.close();
    document.querySelector('[data-view="conversions"]')?.click();
    window.dispatchEvent(new Event('conversion-refresh'));
  }
  window.addEventListener('conversion-open', (event) => void open(event.detail));
  async function open(row) {
    if (appRole === 'viewer' || document.querySelector('dialog[open]')) return;
    const panel = element('dialog', undefined, 'media-conversion-dialog cv-editor');
    dialog = panel;
    panel.id = 'media-conversion-dialog';
    const close = dialogHeader(panel, 'Convert video'),
      status = notice();
    status.textContent = t('Loading…');
    panel.append(status);
    document.body.append(panel);
    let timer, posterTimer,
      sending = false,
      saving = false;
    panel.addEventListener(
      'close',
      () => {
        clearTimeout(timer);
        clearTimeout(posterTimer);
        panel.remove();
      },
      { once: true },
    );
    panel.addEventListener('cancel', (e) => {
      if (sending) e.preventDefault();
    });
    panel.showModal();
    try {
      const [info, worker, storage, preferences] = await Promise.all([
        api('conversions/torrents/' + row.hash),
        api('conversions'),
        api('storage'),
        api('conversions/preferences'),
      ]);
      if (!panel.open) return;
      const form = element('form'),
        files = element('fieldset', undefined, 'cv-files');
      files.append(element('legend', t('Choose videos')));
      const chosen = [];
      for (const file of info.files) {
        const label = element('label', undefined, 'conversion-file'),
          input = element('input');
        input.type = 'checkbox';
        input.value = file.index;
        input.checked = Array.isArray(row.indexes) && row.indexes.includes(file.index);
        label.append(input, MediaSeedFilms.label(file.film, file.name, file.film ? bytes(file.size) : ''));
        if (!file.film) label.append(element('small', bytes(file.size)));
        label.title = file.name;
        files.append(label);
        chosen.push(input);
      }
      // Update images in place. Never replace the choices or change their order.
      let attempts = 0;
      async function fillPosters() {
        if (!panel.open || sending) return;
        try {
          const result = await api('conversions/torrents/' + row.hash);
          if (!panel.open || sending) return;
          const byIndex = new Map(result.files.map((file) => [file.index, file]));
          info.files.forEach((file, i) => {
            const next = byIndex.get(file.index);
            if (file.film?.coverPending && next?.name === file.name && next.size === file.size && next.film?.cover) {
              chosen[i].parentNode.querySelector('.cv-cover')?.replaceWith(MediaSeedFilms.art(next.film));
              file.film = next.film;
            }
          });
          if (++attempts < 6 && result.files.some((f) => f.film?.coverPending))
            posterTimer = setTimeout(fillPosters, 4000);
        } catch { /* Optional artwork must never block a conversion. */ }
      }
      if (info.files.some((file) => file.film?.coverPending))
        posterTimer = setTimeout(fillPosters, 2500);
      const rate = element('select');
      for (const value of [20, 30, 40]) rate.append(new Option(value + ' Mbit/s', String(value)));
      rate.value = row.bitrate || preferences.bitrate || 30;
      const tag = tagInput(preferences),
        dest = info.destinationStorage || info.storage;
      const location = saveLocation(storage, dest?.location),
        folder = element('input');
      folder.value =
        location.value === info.destinationStorage?.location ? info.destinationStorage.folder || '' : '';
      folder.placeholder = t('Leave empty for the root folder');
      location.addEventListener('change', () => {
        folder.value = '';
        sync();
      });
      const copyInfo = element('details', undefined, 'conversion-help');
      copyInfo.append(
        element('summary', t('Where is the copy saved?')),
        element(
          'p',
          t(
            'The new H.265 MKV uses your bitrate and tag in its name. It gets a separate folder outside the torrent. The converted film library needs no additional subfolder. Include the destination in Plex.',
          ),
        ),
        element(
          'p',
          t(
            'Allow space for both copies. Files that would not save space are rejected. The audio adds to the video bitrate. Original names and cleanup rules stay unchanged.',
          ),
        ),
      );
      const fields = element('div', undefined, 'cv-fields');
      fields.append(
        field('Video bitrate', rate),
        field('Your release tag', tag),
        field('Library location', location),
        field('Existing subfolder', folder),
      );
      const start = element('button', t('Start conversion'), 'primary');
      start.type = 'submit';
      const workerStatus = notice(),
        feedback = notice();
      const featureReady = (value) => value.ready && value.capabilities?.includes('conversion-options-v1');
      let ready = featureReady(worker),
        reason = worker.reason;
      function sync() {
        start.disabled = sending || saving || !ready || !chosen.length || !location.value;
        workerStatus.textContent = !ready
          ? t(
              reason ||
                'Update the conversion worker before using conversion options. Existing jobs are preserved.',
            )
          : !chosen.length
            ? t('No videos available in this download.')
            : destinationNotice(location);
      }
      files.addEventListener('change', sync);
      sync();
      form.append(
        element('h3', info.files.length === 1 ? MediaSeedFilms.name(info.files[0].film, info.name)
          : info.files[0]?.film ? info.name.replace(/[._]+/g, ' ').split(/\b(?:nordic|remux|uhd|blu-ray|web-dl|bluray|\d{3,4}p)\b/i)[0].trim() || info.name
            : info.name),
        element('p', t('Creates a lossy copy. Originals keep seeding.'), 'muted'),
        workerStatus,
        files,
        fields,
      );
      if (info.files.some((file) => file.film)) {
        const original = element('details', undefined, 'cv-filenames');
        original.append(element('summary', t('File name')), element('p', info.name, 'conversion-path muted'));
        for (const file of info.files) {
          const line = element('p', file.name, 'conversion-path muted');
          MediaSeedFilms.credit(line, file.film);
          original.append(line);
        }
        files.after(original);
      }
      const target = element('p', undefined, 'muted'),
        preview = element('div', undefined, 'cv-quality');
      form.append(target, preview);
      const cache = new Map();
      function compare() {
        target.textContent = MediaSeedConversionOptions.targetNote(Number(rate.value));
        preview.replaceChildren();
        const indexes = chosen.flatMap((input, i) => input.checked ? [i] : []);
        if (!indexes.length && chosen.length === 1) indexes.push(0);
        if (!info.qualityAvailable || !indexes.length) return;
        const chooser = element('select');
        if (indexes.length > 1) {
          for (const i of indexes) {
            const file = info.files[i];
            chooser.append(new Option(MediaSeedFilms.name(file.film, file.name), i));
          }
          preview.append(field('Compare video', chooser));
        }
        const line = element('p');
        line.setAttribute('role', 'status');
        preview.append(line);
        async function read() {
          const file = info.files[Number(chooser.value || indexes[0])];
          line.textContent = t('Loading…');
          if (!cache.has(file.index))
            cache.set(file.index, api('conversions/torrents/' + row.hash + '/quality/' + file.index).catch(() => null));
          const result = await cache.get(file.index);
          if (file !== info.files[Number(chooser.value || indexes[0])]) return;
          const quality = result?.name === file.name && result.size === file.size ? result.quality : null;
          line.textContent = MediaSeedConversionOptions.qualityLine(quality, rate.value);
          if (!quality) cache.delete(file.index);
        }
        chooser.onchange = read;
        void read();
      }
      files.addEventListener('change', compare);
      rate.addEventListener('change', compare);
      compare();
      const options = MediaSeedConversionOptions.mount(form, preferences.options);
      const save = MediaSeedConversionOptions.button('Save as default', async () => {
        if (save.disabled || appRole === 'viewer' || !tag.reportValidity() || !options.valid()) return;
        saving = save.disabled = true;
        sync();
        try {
          await api(
            'conversions/preferences',
            { bitrate: Number(rate.value), release_tag: tag.value, options: options.value() },
            'PUT',
          );
          report(feedback, t('Defaults saved.'));
        } catch (error) {
          report(feedback, t(error.message));
        } finally {
          saving = save.disabled = false;
          sync();
        }
      });
      form.append(copyInfo, feedback, footer(save, start));
      status.replaceWith(form);
      async function readiness() {
        if (!panel.open || sending) return;
        try {
          const value = await api('conversions');
          ready = featureReady(value);
          reason = value.reason;
        } catch (error) {
          ready = false;
          reason = error.message;
        }
        if (!panel.open) return;
        sync();
        if (!ready) timer = setTimeout(readiness, 5000);
      }
      if (!ready) timer = setTimeout(readiness, 5000);
      form.onsubmit = async (event) => {
        event.preventDefault();
        if (start.disabled || sending || appRole === 'viewer') return;
        const indexes = chosen.filter((input) => input.checked).map((input) => Number(input.value));
        if (!indexes.length) {
          workerStatus.textContent = t('Choose at least one video');
          files.scrollIntoView({ block: 'nearest' });
          chosen[0]?.focus();
          return;
        }
        sending = true;
        start.disabled = close.disabled = save.disabled = true;
        start.textContent = t('Adding…');
        try {
          await api('conversions', {
            torrent_hash: row.hash,
            indexes,
            bitrate: Number(rate.value),
            location: location.value,
            folder: folder.value,
            release_tag: tag.value,
            options: options.value(),
          });
          await history();
          window.dispatchEvent(new Event('conversion-queued'));
        } catch (error) {
          report(feedback, t(error.message));
          sending = false;
          close.disabled = save.disabled = false;
          sync();
          start.textContent = t('Start conversion');
        }
      };
    } catch (error) {
      status.textContent = t(error.message);
    }
  }

  function decorate() {
    const toolbar = document.querySelector('#torrent-move-toolbar');
    const historyButton = toolbar?.querySelector('[data-conversion-history]');
    if (typeof appRole === 'undefined' || appRole === 'viewer') {
      historyButton?.remove();
      return;
    }
    const label = text('Conversions', 'Konverteringer');
    if (historyButton) {
      if (historyButton.textContent !== label) historyButton.textContent = label;
    } else if (toolbar) {
      const b = button('Conversions', 'Konverteringer', history);
      b.dataset.conversionHistory = '';
      toolbar.prepend(b);
    }
    for (const item of document.querySelectorAll('#torrents>.torrent')) {
      const menu = item.querySelector('.torrent-menu-content');
      if (!menu || menu.querySelector('[data-convert-video]')) continue;
      const row = torrents.find((row) => row.hash === item.dataset.hash);
      if (!row || row.progress !== 1) continue;
      const b = button('Convert video…', 'Konvertér video…', () => {
        item.querySelector('.torrent-menu').open = false;
        void open(row);
      });
      b.dataset.convertVideo = '';
      b.className = 'torrent-menu-choice';
      menu.append(b);
    }
  }
  const list = document.querySelector('#torrents');
  if (list) new MutationObserver(records => {
    if (records.some(({target}) => target === list || target.matches('.torrent'))) decorate();
  }).observe(list, { childList: true, subtree: true });
  setInterval(decorate, 2000);
  decorate();
})();
