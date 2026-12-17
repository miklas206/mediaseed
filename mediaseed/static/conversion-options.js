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
    check('dolby_vision', 'Keep Dolby Vision (profile 7 becomes 8.1)');
    set.append(
      element(
        'p',
        t(
          'Faster presets can reduce quality at the same bitrate. Resolution and frame rate are preserved. HDR is never converted to SDR.',
        ),
        'muted',
      ),
    );
    select('audio', 'Audio tracks', [
      ['all', 'Keep all audio tracks'],
      ['languages', 'Selected languages only'],
      ['none', 'No audio'],
    ]);
    languages('audio_languages', 'Audio languages, e.g. dan, eng');
    select('subtitles', 'Embedded subtitles', [
      ['all', 'Keep all subtitles'],
      ['languages', 'Selected languages only'],
      ['none', 'No subtitles'],
    ]);
    languages('subtitle_languages', 'Subtitle languages, e.g. dan, eng');
    check('external_subtitles', 'Include external subtitles matching the language selection');
    check('chapters', 'Keep chapters');
    check('attachments', 'Keep attachments, images and NFO');
    set.append(
      element(
        'p',
        t(
          'Audio is copied at original quality. Choosing languages requires tagged tracks. Attachments may include subtitle fonts.',
        ),
        'muted',
      ),
    );
    function sync() {
      for (const [mode, key] of [
        ['audio', 'audio_languages'],
        ['subtitles', 'subtitle_languages'],
      ]) {
        controls[key].disabled = controls[mode].value !== 'languages';
        controls[key].parentElement.hidden = controls[key].disabled;
      }
      controls.external_subtitles.disabled = controls.subtitles.value === 'none';
    }
    controls.audio.onchange = sync;
    controls.subtitles.onchange = sync;
    sync();
    const details = element('details', undefined, 'conversion-advanced');
    const recap = element('p', undefined, 'cv-recap muted');
    function describe() {
      recap.textContent =
        t(
          controls.audio.value === 'none'
            ? 'No audio included.'
            : controls.audio.value === 'all'
              ? 'All original audio, including Atmos, is kept.'
              : 'Only selected audio languages are kept. Check the language of your Atmos track.',
        ) +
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
      value: () =>
        Object.fromEntries(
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
        ),
    };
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
    mount,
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
