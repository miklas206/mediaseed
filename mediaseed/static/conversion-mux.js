/* Only an explicitly confirmed timing is passed to the existing lossless mux queue. */
(() => {
  const page = document.getElementById('conversions');
  if (!page) return;
  const $ = id => document.getElementById(id);
  const container = $('conversion-mux-recommendations'), state = $('conversion-mux-state');
  let timer, running = false, signature = '';
  const writable = () => typeof appRole !== 'undefined' && appRole !== 'viewer';

  function button(text, action) {
    const node = element('button', text);
    node.type = 'button';
    node.onclick = action;
    return node;
  }

  function field(text, control) {
    const label = element('label', text, 'mux-field');
    label.append(control);
    return label;
  }

  const signed = n => (n > 0 ? '+' : '') + n;
  const clock = seconds => [Math.floor(seconds / 3600), Math.floor(seconds / 60) % 60, Math.floor(seconds) % 60]
    .map(v => String(v).padStart(2, '0')).join(':');

  function comparison(row, dialog, delay, confirm, submit) {
    const section = element('section', undefined, 'mux-check');
    const header = element('div', undefined, 'mux-controls');
    const run = button(t("Compare three points"), () => inspect('match'));
    run.dataset.muxMatch = '';
    header.append(element('h3', t("Compare audio")), run);
    const points = element('div', undefined, 'mux-measurements');
    const explanation = element('p', t("Compare the original and the new track. Review a clip before saving."));
    explanation.setAttribute('role', 'status');
    const accept = button('', () => {
      delay.value = String(suggestion);
      delay.dispatchEvent(new Event('input'));
      delay.focus();
    });
    accept.hidden = true;
    accept.dataset.muxApply = '';
    const options = element('div', undefined, 'mux-inputs');
    const point = element('select');
    const names = [t("Beginning"), t("Middle"), t("End")];
    names.forEach((name, i) => point.append(new Option(name, String(i))));
    point.value = '1';
    const preview = button(t("Create preview"), () => inspect('preview'));
    preview.dataset.muxPreview = '';
    options.append(field(t("Audio delay in milliseconds"), delay), field(t("Preview section"), point), preview);
    const player = element('video');
    player.controls = true;
    player.playsInline = true;
    player.hidden = true;
    const note = element('p', '', 'mux-notice');
    note.setAttribute('role', 'status');
    section.append(header, points, explanation, accept, options,
      element('p', t("Positive values play audio later. Negative values play it earlier."), 'muted'), note, player);

    let busy = false, suggestion = null, url = '';
    function resetPlayer() {
      if (url) {
        player.pause();
        player.removeAttribute('src');
        player.load();
        URL.revokeObjectURL(url);
        url = '';
      }
      player.hidden = true;
      note.textContent = '';
    }
    player.onerror = () => {
      if (url) note.textContent = t("This browser could not play the clip. Try another supported browser.");
    };
    delay.oninput = () => { confirm.checked = false; resetPlayer(); };
    point.onchange = resetPlayer;
    dialog.addEventListener('close', resetPlayer, {once:true});

    function results(result) {
      suggestion = result.delayMs;
      const reasons = {
        consistent: t("The timing agrees across the measured sections. Check the preview before confirming."),
        'different-cuts': t("Timing varies. These may be different cuts or the sound may drift. A single delay cannot fix every section."),
        uncertain: t("The sound did not match clearly in at least two places. Check for silence, different mixes or another edition."),
        'too-short': t("The files are too short for three measurements. Use the preview."),
      };
      explanation.textContent = reasons[result.reason] || reasons.uncertain;
      section.dataset.result = result.reason;
      result.points.forEach((reading, i) => {
        const sample = element('div');
        sample.append(element('span', names[i]), element('small', clock(reading.at), 'muted'),
          element('strong', reading.delayMs == null ? t("No match") : signed(reading.delayMs) + ' ms'));
        points.append(sample);
      });
      if (Number.isInteger(suggestion) && result.reason === 'consistent') {
        accept.textContent = t("Use {delay} ms", {delay:signed(suggestion)});
        accept.hidden = false;
      }
    }

    async function inspect(kind) {
      if (busy || (kind === 'preview' && !delay.reportValidity())) return;
      const disabled = submit.disabled;
      busy = true;
      resetPlayer();
      if (kind === 'match') {
        confirm.checked = false;
        points.replaceChildren();
        suggestion = null;
        delete section.dataset.result;
        accept.hidden = true;
        explanation.textContent = t("Checking the beginning, middle and end…");
      } else {
        note.textContent = t("Creating a short preview…");
      }
      const controls = [run, accept, delay, point, preview, confirm];
      controls.forEach(control => { control.disabled = true; });
      submit.disabled = true;
      try {
        const body = {proposal:row.id};
        if (kind === 'preview') {
          body.delay_ms = Number(delay.value);
          body.point = Number(point.value);
          body.format = player.canPlayType('video/mp4; codecs="avc1.42E01E, mp4a.40.2"') ? 'mp4' : 'webm';
        }
        const data = await api('conversions/mux/' + kind, body);
        if (!dialog.open) return;
        if (kind === 'match') results(data);
        else {
          url = URL.createObjectURL(data);
          player.src = url;
          player.hidden = false;
          note.textContent = t("Preview with {delay} ms delay", {delay:signed(body.delay_ms)});
          player.setAttribute('aria-label', note.textContent);
          player.scrollIntoView({block:'nearest'});
        }
      } catch (error) {
        if (dialog.open) (kind === 'match' ? explanation : note).textContent = t(error.message);
      } finally {
        controls.forEach(control => { control.disabled = false; });
        submit.disabled = disabled;
        busy = false;
      }
    }
    return section;
  }

  async function choose(row) {
    try {
      const storage = await api('storage');
      if (document.querySelector('dialog[open]')) return;
      const dialog = element('dialog', undefined, 'media-conversion-dialog conversion-mux-dialog');
      dialog.setAttribute('aria-label', t("Combine video and audio"));
      dialog.append(element('h2', t("Combine video and audio")),
        element('p', t("Video from {name}", {name:row.video.name}), 'conversion-path'),
        element('p', t("Audio from {name}", {name:row.donor.name}) + ' · ' + row.audio, 'conversion-path'));
      const form = element('form'), location = element('select');
      location.required = true;
      for (const item of storage.locations || []) if (item.writable) location.append(new Option(item.label, item.id));
      location.value = [...location.options].some(o => o.value === 'converted-movies') ? 'converted-movies'
        : [...location.options].some(o => o.value === storage.defaultLocation) ? storage.defaultLocation : location.options[0]?.value || '';
      const delay = element('input');
      Object.assign(delay, {type:'number', min:'-5000', max:'5000', step:'1', value:'0', required:true});
      const confirmLabel = element('label', undefined, 'conversion-remove-confirm'), confirm = element('input');
      confirm.type = 'checkbox';
      confirm.required = true;
      confirmLabel.append(confirm, element('span', t("I checked that the cuts match and the audio is in sync.")));
      const status = element('p', '', 'mux-notice');
      status.setAttribute('role', 'status');
      const submit = element('button', t("Create mux copy"), 'primary');
      submit.type = 'submit';
      const close = button(t("Close"), () => dialog.close());
      const actions = element('div', undefined, 'mux-controls');
      actions.append(close, submit);
      let sending = false;
      form.append(comparison(row, dialog, delay, confirm, submit),
        field(t("Save the new copy in"), location),
        element('p', t("A new MKV keeps the video, existing audio, subtitles and chapters. The added track becomes the default. Both originals stay intact."), 'muted'),
        confirmLabel, status, actions);
      dialog.append(form);
      document.body.append(dialog);
      dialog.addEventListener('close', () => dialog.remove(), {once:true});
      dialog.addEventListener('cancel', e => { if (sending) e.preventDefault(); });
      dialog.showModal();
      if (!location.options.length) {
        submit.disabled = true;
        status.textContent = t("Set up a writable storage location in Settings before combining tracks.");
      }
      form.onsubmit = async event => {
        event.preventDefault();
        if (!confirm.checked || sending || submit.disabled) return;
        sending = true;
        submit.disabled = close.disabled = true;
        const body = {proposal:row.id, location:location.value, folder:'', delay_ms:Number(delay.value), confirmed_same_cut_and_sync:true};
        status.textContent = t("Checking originals and adding to the queue…");
        form.querySelectorAll('input, select, button').forEach(control => { control.disabled = true; });
        try {
          await api('conversions/mux', body);
          dialog.close();
          showNotification(t("The mux copy is queued. Both originals are preserved."), 'success');
          window.dispatchEvent(new Event('conversion-queued'));
          window.dispatchEvent(new Event('conversion-refresh'));
          void refresh();
        } catch (error) {
          status.textContent = t(error.message);
          form.querySelectorAll('input, select, button').forEach(control => { control.disabled = false; });
        } finally { sending = false; }
      };
    } catch (error) { notify(error); }
  }

  function render(result) {
    $('conversion-mux-analyze').hidden = !writable();
    state.textContent = !result.ready ? t(result.reason) : !result.scanned ? t("Analyze complete files to find matching editions.")
      : [t("{total} videos · {pending} awaiting metadata · {matches} combinations", {...result, matches:result.rows.length}),
        result.errors ? t("{count} could not be checked", {count:result.errors}) : '',
        result.truncated ? t("Limited to 80 torrents and 240 video files") : ''].filter(Boolean).join(' · ');
    const rows = result.ready ? (result.rows || []) : [];
    const next = JSON.stringify([rows, writable(), locale()]);
    if (next === signature) return;
    signature = next;
    container.replaceChildren();
    for (const row of rows) {
      const card = element('article', undefined, 'conversion-advice-row');
      card.append(element('h3', row.video.name),
        element('p', t("Video · {better} instead of {old}", {better:row.video.resolution, old:row.donor.resolution})),
        element('p', t("Better audio · {better} instead of {old}", {better:row.audio, old:row.replaces.join(' / ')}), 'conversion-saving'),
        element('p', t("Audio from {name}", {name:row.donor.name}), 'conversion-path muted'));
      if (writable()) card.append(button(t("Choose combination"), () => choose(row)));
      container.append(card);
    }
  }

  async function refresh() {
    clearTimeout(timer);
    if (page.hidden || running) return;
    running = true;
    try {
      const result = await api('conversions/mux/recommendations');
      if (!page.hidden) render(result);
    } catch (error) {
      signature = '';
      container.replaceChildren();
      state.textContent = t("Could not load suggestions. {reason}", {reason:t(error.message)});
    } finally { running = false; if (!page.hidden) timer = setTimeout(refresh, 4000); }
  }
  $('conversion-mux-analyze').onclick = async () => {
    const action = $('conversion-mux-analyze');
    action.disabled = true;
    state.textContent = t("Looking for complete movies and episodes…");
    try { await api('conversions/mux/analyze', {}); void refresh(); }
    catch (error) { state.textContent = t(error.message); }
    finally { action.disabled = false; }
  };
  new MutationObserver(() => { if (page.hidden) clearTimeout(timer); else void refresh(); }).observe(page, {attributes:true, attributeFilter:['hidden']});
  window.addEventListener('conversion-refresh', () => void refresh());
})();
