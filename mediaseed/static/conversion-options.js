/* Shared forms for one film and a reviewed batch. */
(() => {
  const defaults = {
    dolby_vision: false,
    preset: 'P7',
    audio: 'all',
    audio_languages: ['dan', 'eng'],
    subtitles: 'all',
    subtitle_languages: ['dan', 'eng'],
    chapters: true,
    attachments: true,
    archive_nfo: true,
    copy_nfo: false,
    copy_images: false,
    external_subtitles: true,
  };
  function setText(node, value) {
    const next = String(value ?? '');
    if (node.textContent !== next) node.textContent = next;
  }
  function button(label, action) {
    const node = element('button', t(label));
    node.type = 'button';
    node.onclick = action;
    return node;
  }
  function notice() {
    const p = element('p', undefined, 'cv-notice');
    p.setAttribute('role', 'status');
    return p;
  }
  function field(title, input) {
    const label = element('label');
    label.append(element('span', t(title)), input);
    return label;
  }
  function dialogHeader(panel, title) {
    const close = button('Close', () => panel.close()),
      heading = element('header', undefined, 'cv-dialog-title');
    panel.setAttribute('aria-label', t(title));
    heading.append(element('h2', t(title)), close);
    panel.append(heading);
    return close;
  }
  function footer(...controls) {
    const node = element('div', undefined, 'cv-actions');
    node.append(...controls);
    return node;
  }
  function saveLocation(storage, preferred) {
    const select = element('select');
    select.required = true;
    const writable = (storage.locations || []).filter((row) => row.writable && row.available !== false);
    for (const item of writable) select.append(new Option(item.label, item.id));
    const order = ['converted-movies', preferred ?? storage.defaultLocation ?? 'local'];
    select.value = order.find((id) => writable.some((item) => item.id === id)) || '';
    if (!select.value) {
      select.prepend(
        new Option(t(writable.length ? 'Choose a library' : 'No writable library'), '', true, true),
      );
      select.options[0].disabled = true;
    }
    return select;
  }
  function destinationNotice(location) {
    return location.value
      ? ''
      : t(
          location.options.length > 1
            ? 'Choose a writable output library'
            : 'Connect a writable library in MediaHub before adding conversions.',
        );
  }
  function feedback(node, message) {
    setText(node, message);
    if (node.isConnected && message) node.scrollIntoView({ block: 'nearest' });
  }
  function tagInput(preferences) {
    const tag = element('input');
    tag.value = preferences.release_tag || 'MDTech';
    tag.maxLength = 32;
    tag.pattern = '[A-Za-z0-9][A-Za-z0-9_\\-]{0,31}';
    tag.required = true;
    return tag;
  }
  function mount(parent, saved = {}) {
    const value = { ...defaults, ...saved },
      set = element('fieldset', undefined, 'conversion-options');
    set.append(element('legend', t('Tracks and quality')));
    const controls = {};
    function check(key, title) {
      const label = element('label', undefined, 'conversion-option-check'),
        input = element('input');
      input.type = 'checkbox';
      input.checked = !!value[key];
      input.dataset.option = key;
      label.append(input, element('span', t(title)));
      set.append(label);
      controls[key] = input;
    }
    function select(key, title, choices) {
      const input = element('select');
      input.dataset.option = key;
      for (const [v, label] of choices) input.append(new Option(t(label), v));
      input.value = value[key];
      set.append(field(title, input));
      controls[key] = input;
    }
    function languages(key, title) {
      const input = element('input');
      input.value = value[key].join(', ');
      input.dataset.option = key;
      input.maxLength = 70;
      input.pattern = '[a-z]{3}(, *[a-z]{3})*';
      input.required = true;
      set.append(field(title, input));
      controls[key] = input;
    }
    select('preset', 'Encoder preset', [
      ['P7', 'High quality · P7'],
      ['P5', 'Balanced · P5'],
      ['P4', 'Faster · P4'],
    ]);
    const presetHelp = element('p', undefined, 'muted');
    function explain() {
      presetHelp.textContent = t({
        P7: 'P7 takes the most time and aims to preserve fine detail.',
        P5: 'P5 balances speed and detail. Fine textures may look softer than with P7.',
        P4: 'P4 prioritises speed. Fast movement and grain can lose more detail.',
      }[controls.preset.value]) + ' ' + t('The preset does not change the video target. Resolution and frame rate stay the same.');
    }
    explain();
    controls.preset.addEventListener('change', explain);
    set.append(presetHelp);
    check('dolby_vision', 'Keep Dolby Vision (profile 7 becomes 8.1)');
    set.append(element('p', t('All original tracks are preserved. TrueHD Atmos comes first, then original E-AC-3 Atmos if TrueHD Atmos is missing. For older players we reuse suitable AC-3 in the main language or add a lossy copy without Atmos. Mono and stereo keep their channel count.'), 'muted'));
    select('subtitles', 'Embedded subtitles', [
      ['all', 'Keep all subtitles'],
      ['languages', 'Selected languages only'],
      ['none', 'No subtitles'],
    ]);
    languages('subtitle_languages', 'Subtitle languages, e.g. dan, eng');
    check('external_subtitles', 'Include external subtitles matching the language selection');
    check('chapters', 'Keep chapters');
    check('attachments', 'Keep embedded attachments and subtitle fonts');
    set.append(element('strong', t('Source files')));
    check('archive_nfo', 'Save the original NFO separately in History');
    check('copy_nfo', 'Copy the original NFO to the movie folder');
    check('copy_images', 'Copy matching images to the movie folder');
    set.append(
      element(
        'p',
        t(
          'The uploader creates a new MDTECH NFO. The original stays separate as source documentation.',
        ),
        'muted',
      ),
    );
    function sync() {
      for (const [mode, key] of [
        ['subtitles', 'subtitle_languages'],
      ]) {
        controls[key].disabled = controls[mode].value !== 'languages';
        controls[key].parentElement.hidden = controls[key].disabled;
      }
      controls.external_subtitles.disabled = controls.subtitles.value === 'none';
    }
    controls.subtitles.onchange = sync;
    sync();
    const details = element('details', undefined, 'conversion-advanced');
    const recap = element('p', undefined, 'cv-recap muted');
    function describe() {
      recap.textContent =
        t('All original audio, including Atmos, is kept.') +
        ' ' +
        t(
          controls.dolby_vision.checked
            ? 'Dolby Vision is kept.'
            : 'Dolby Vision is off. HDR10 is kept if present.',
        );
    }
    set.addEventListener('change', describe);
    describe();
    set.addEventListener(
      'invalid',
      () => {
        details.open = true;
      },
      true,
    );
    details.append(element('summary', t('Audio, subtitles and quality')), set);
    parent.append(details, recap);
    return {
      valid: () => Object.values(controls).every((input) => input.reportValidity()),
      value: () => ({ audio: 'all', ...Object.fromEntries(
          Object.entries(controls).map(([key, input]) => [
            key,
            input.type === 'checkbox'
              ? input.checked
              : key.endsWith('_languages')
                ? input.disabled
                  ? defaults[key]
                  : input.value.split(',').map((v) => v.trim())
                : input.value,
          ]),
        ) }),
    };
  }
  function mbps(bps) {
    return bps ? (bps / 1e6).toLocaleString(MediaAppI18n.locale(), {maximumFractionDigits: 2}) : '–';
  }
  function qualityLine(info, target) {
    if (!info?.sizes) return t('Original bitrate unavailable');
    const parts = [
      info.videoBps
        ? t('Video {from} → target {to} Mbit/s', {from: mbps(info.videoBps), to: target})
        : t('Original bitrate unavailable'),
      t('About {size}', {size: bytes(info.sizes[target])}),
      info.mainAudio,
      info.extraBps ? '+ ' + (info.backupLabel || 'AC-3 5.1 · 640 kbit/s') : info.extraBps === 0 ? t('No backup needed') : '',
    ];
    if (info.videoBps && target * 1e6 >= info.videoBps)
      parts.push(t('A higher target cannot restore detail.'));
    return parts.filter(Boolean).join(' · ');
  }
  function targetNote(rate, pc = false) {
    return t(pc ? 'H.265 target {rate} Mbit/s.' : 'H.265 target {rate} Mbit/s, limit {limit} Mbit/s.', {rate, limit: rate * 1.5})
      + ' ' + t('The actual bitrate varies. Lower targets save more space and can reduce detail. Audio adds to the total.');
  }
  function summary(options) {
    const value = { ...defaults, dolby_vision: true, ...options };
    const tracks = (key) =>
      value[key] === 'languages'
        ? value[key + '_languages'].join('/')
        : t(value[key] === 'none' ? 'none' : 'all');
    return [
      t(value.dolby_vision ? 'Dolby Vision kept' : 'No Dolby Vision'),
      value.preset,
      t('Audio: {tracks}', { tracks: tracks('audio') }),
      t('Subtitles: {tracks}', { tracks: tracks('subtitles') }),
    ].join(' · ');
  }
  window.MediaSeedConversionOptions = {
    mount, qualityLine, targetNote, mbps,
    summary,
    button,
    setText,
    field,
    dialogHeader,
    saveLocation,
    tagInput,
    footer,
    notice,
    destinationNotice,
    feedback,
  };
})();
