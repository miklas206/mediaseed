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
    let timer,
      sending = false,
      saving = false;
    panel.addEventListener(
      'close',
      () => {
        clearTimeout(timer);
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
        label.append(input, element('span', file.name), element('small', bytes(file.size)));
        files.append(label);
        chosen.push(input);
      }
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
        element('h3', info.name),
        element('p', t('Creates a lossy copy. Originals keep seeding.'), 'muted'),
        workerStatus,
        files,
        fields,
      );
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
