/* Conversion workspace. Only explicit user actions submit changes. */
(() => {
  const page = document.querySelector('#conversions');
  if (!page) return;
  const $ = (id) => document.getElementById(id);
  const {
    button: btn,
    setText,
    field,
    dialogHeader,
    saveLocation,
    tagInput,
    footer,
    notice,
    destinationNotice,
    feedback,
  } = MediaSeedConversionOptions;
  const mutate = () => typeof appRole !== 'undefined' && appRole !== 'viewer';
  const selected = new Map(),
    pages = new Map(),
    expanded = new Set();
  const historyGroups = {
    all: 'All statuses',
    kept: 'Original kept',
    pending: 'Removal in progress',
    removed: 'Original removed',
    issues: 'Failed or cancelled',
    discarded: 'Converted copy removed',
  };
  const phases = {
    queued: 'Queued',
    encoding: 'Encoding',
    muxing: 'Muxing',
    verifying: 'Verifying',
    ready: 'Publishing',
    complete: 'Finished',
    cancelled: 'Cancelled',
    error: 'Needs review',
  };
  const activePhases = ['encoding', 'muxing', 'verifying', 'ready'];
  let running = false,
    queuedRefresh = false,
    timer,
    selectionVersion = 0,
    latestJobs = null,
    latestAdvice = null,
    historyFilter = 'all',
    identity;
  function historyGroup(job) {
    if (job.convertedRemoval?.status === 'removed') return 'discarded';
    if (job.convertedRemoval?.status === 'pending') return 'pending';
    if (job.status !== 'complete') return 'issues';
    if (job.originalRemoval?.status === 'removed') return 'removed';
    if (job.originalRemoval?.status === 'pending') return 'pending';
    return 'kept';
  }
  function duration(value) {
    const minutes = Math.max(1, Math.round(value / 60));
    return minutes >= 60
      ? t('{hours} h {minutes} min', { hours: Math.floor(minutes / 60), minutes: minutes % 60 })
      : minutes + ' min';
  }

  // Keep the switch in place as counts arrive. The first layout, language
  // changes and a resized viewport must not animate from a stale position.
  const bar = page.querySelector('[role=tablist]');
  const tabs = [...bar.querySelectorAll('[data-conversion-view]')];
  const pill = bar.querySelector('.t-tabs-pill');
  const activeTab = () => tabs.find((tab) => tab.getAttribute('aria-selected') === 'true');
  function moveTo(tab, animate) {
    if (!bar.offsetWidth) return;
    const prev = pill.style.transition;
    if (!animate) pill.style.transition = 'none';
    pill.style.transform = 'translateX(' + tab.offsetLeft + 'px)';
    pill.style.width = tab.offsetWidth + 'px';
    if (!animate) {
      void pill.offsetWidth;
      pill.style.transition = prev;
    }
  }
  function onLayout() {
    moveTo(activeTab(), false);
  }
  const layout = new ResizeObserver(onLayout);
  layout.observe(bar);
  for (const tab of tabs) layout.observe(tab);
  function view(name, focus = false) {
    const target = tabs.find((tab) => tab.dataset.conversionView === name);
    if (!target) return;
    const previous = activeTab(),
      changed = previous !== target;
    for (const tab of tabs) {
      const active = tab === target;
      tab.setAttribute('aria-selected', String(active));
      tab.tabIndex = active ? 0 : -1;
      const panel = $(tab.getAttribute('aria-controls'));
      if (panel.hidden === active) {
        if (active)
          panel.dataset.direction = tabs.indexOf(target) > tabs.indexOf(previous) ? 'next' : 'previous';
        panel.hidden = !active;
      }
    }
    moveTo(target, changed);
    if (focus) target.focus({ preventScroll: true });
    // A sticky tab may have been used halfway down a long list. Start the new
    // panel at its heading without sliding the controls out from under the pointer.
    if ((changed || focus) && window.scrollY > 0) {
      const pinned = getComputedStyle(bar).position === 'sticky' ? bar : bar.parentElement;
      const top = parseFloat(getComputedStyle(pinned).top) || 0;
      if (page.getBoundingClientRect().top < top) window.scrollTo({ top: 0, behavior: 'instant' });
    }
  }
  // Keep the four tabs in the document flow. The phone's single header
  // offers the same choices, even deep in the library or queue.
  const shortcuts = globalThis.MediaSeedMenu?.shortcuts;
  if (shortcuts) {
    const options = tabs.map((tab) => {
      const option = document.createElement('button');
      option.type = 'button';
      option.setAttribute('aria-controls', tab.getAttribute('aria-controls'));
      const label = document.createElement('span');
      label.className = 'app-shortcut-label';
      const count = document.createElement('span');
      count.className = 'cv-count';
      option.append(tab.querySelector('.cv-icon').cloneNode(true), label, count);
      option.onclick = () => {
        view(tab.dataset.conversionView);
        window.scrollTo({ top: 0, behavior: 'instant' });
      };
      shortcuts.append(option);
      return { tab, option, label, count };
    });
    function updateShortcuts() {
      shortcuts.hidden = page.hidden;
      if (page.hidden) return;
      shortcuts.setAttribute('aria-label', bar.getAttribute('aria-label'));
      for (const { tab, option, label, count } of options) {
        setText(label, tab.querySelector('span').textContent);
        setText(count, tab.querySelector('.cv-count')?.textContent || '');
        if (tab === activeTab()) option.setAttribute('aria-current', 'page');
        else option.removeAttribute('aria-current');
      }
    }
    const observer = new MutationObserver(updateShortcuts);
    observer.observe(page, { attributes: true, attributeFilter: ['hidden'] });
    observer.observe(bar, {
      attributes: true, attributeFilter: ['aria-selected', 'aria-label'],
      childList: true, characterData: true, subtree: true,
    });
    updateShortcuts();
  }
  for (const tab of tabs)
    tab.onclick = () =>
      view(tab.dataset.conversionView, Boolean(document.activeElement?.closest('.cv-panel')));
  bar.addEventListener('keydown', (event) => {
    const i = tabs.indexOf(event.target);
    if (i < 0 || event.altKey || event.metaKey || event.ctrlKey) return;
    const next = {
      ArrowLeft: (i + tabs.length - 1) % tabs.length,
      ArrowRight: (i + 1) % tabs.length,
      Home: 0,
      End: tabs.length - 1,
    }[event.key];
    if (next === undefined) return;
    event.preventDefault();
    view(tabs[next].dataset.conversionView, true);
  });
  window.addEventListener('conversion-queued', () => view('queue', true));
  window.addEventListener('conversion-review-failure', () => {
    $('conversion-history-search').value = '';
    historyFilter = 'issues';
    firstPage('conversion-completed');
    if (latestJobs) jobs(latestJobs);
    view('history', true);
    void refresh();
  });

  // Preserve the actual row nodes while the worker is polled. Even a progress
  // update shouldn't replace a focused control, close a disclosure or move a hit target.
  function paged(id, rows, render, empty, signature) {
    const container = $(id),
      count = Math.max(1, Math.ceil(rows.length / 5));
    let state = pages.get(id);
    if (!state) {
      const pager = element('nav', undefined, 'conversion-pagination');
      pager.id = id + '-pages';
      container.after(pager);
      function turn(step) {
        state.index += step;
        paged(id, ...state.args);
        const top = container.querySelector('article') || container;
        top.tabIndex = -1;
        top.focus({ preventScroll: true });
        top.scrollIntoView({ block: 'start' });
      }
      pager.append(
        btn('Previous', () => turn(-1)),
        element('span'),
        btn('Next', () => turn(1)),
      );
      state = { index: 1, pager };
      pages.set(id, state);
    }
    state.args = [rows, render, empty, signature];
    state.index = Math.min(count, Math.max(1, state.index));
    const { pager, index } = state,
      start = (index - 1) * 5;
    pager.setAttribute('aria-label', t('Browse results'));
    pager.hidden = count <= 1;
    pager.children[0].disabled = index === 1;
    pager.children[2].disabled = index === count;
    setText(pager.children[1], t('Page {0} of {1}', { 0: index, 1: count }) + ' · ' + rows.length);
    const old = new Map([...container.children].map((node) => [node.dataset.item, node]));
    const wanted = rows.slice(start, start + 5).map((row) => {
      const key = String(row.id ?? row.hash + ':' + row.index);
      const mark = JSON.stringify([signature ? signature(row) : row, mutate(), locale()]);
      let node = old.get(key);
      if (!node || node.cvData !== mark) {
        const previous = node;
        node = render(row);
        node.dataset.item = key;
        node.cvData = mark;
        if (previous) {
          if (previous.querySelector('.cv-more[aria-expanded=true]') && node.querySelector('.cv-more')) {
            node.querySelector('.cv-more').setAttribute('aria-expanded', 'true');
            node.querySelector('.cv-more-actions').hidden = false;
          }
          for (const open of previous.querySelectorAll('details[open]')) {
            const current = node.querySelector('details.' + (open.classList[0] || 'cv-estimate'));
            if (current) current.open = true;
          }
        }
      }
      if (node.classList.contains('conversion-running')) progress(node, row);
      return node;
    });
    if (!wanted.length) {
      const line = old.get('empty') || element('p', undefined, 'cv-empty muted');
      line.dataset.item = 'empty';
      setText(line, empty);
      wanted.push(line);
    }
    const focus = document.activeElement,
      wasFocused = container.contains(focus) && focus.closest('[data-item]');
    const slot = wasFocused ? [...wasFocused.querySelectorAll('input,button,summary')].indexOf(focus) : -1;
    for (const child of [...container.children]) if (!wanted.includes(child)) child.remove();
    for (const [index, node] of wanted.entries())
      if (container.children[index] !== node) container.insertBefore(node, container.children[index] || null);
    if (wasFocused && slot >= 0 && !focus.isConnected) {
      const match = wanted.find((node) => node.dataset.item === wasFocused.dataset.item);
      const control = match?.querySelectorAll('input,button,summary')[slot];
      if (
        control?.tagName === focus.tagName &&
        (!focus.type || control.type === focus.type) &&
        (focus.tagName === 'INPUT' || control.textContent === focus.textContent)
      )
        control.focus({ preventScroll: true });
      else if (match) {
        match.tabIndex = -1;
        match.focus({ preventScroll: true });
      }
    }
  }
  function firstPage(id) {
    if (pages.has(id)) pages.get(id).index = 1;
  }
  $('conversion-advice-search').oninput = () => {
    firstPage('conversion-recommendations');
    if (latestAdvice) recommendations(latestAdvice);
  };
  $('conversion-advice-sort').onchange = $('conversion-advice-search').oninput;
  $('conversion-history-search').oninput = () => {
    firstPage('conversion-completed');
    if (latestJobs) jobs(latestJobs);
  };
  $('conversion-history-filters').onchange = (event) => {
    historyFilter = event.target.value;
    firstPage('conversion-completed');
    if (latestJobs) jobs(latestJobs);
  };
  function confirmAction(title, message, action, run) {
    const dialog = element('dialog', undefined, 'media-conversion-dialog cv-confirm');
    dialog.setAttribute('aria-label', title);
    const cancel = btn('Go back', () => dialog.close()),
      submit = btn(action, async () => {
        if (submit.disabled || !mutate()) return;
        submit.disabled = cancel.disabled = true;
        try {
          await run();
          dialog.close();
        } catch (error) {
          status.textContent = t(error.message);
          submit.disabled = cancel.disabled = false;
        }
      });
    cancel.autofocus = true;
    submit.className = 'danger';
    const actions = element('div', undefined, 'cv-actions'),
      status = element('p', undefined, 'error');
    status.setAttribute('role', 'alert');
    actions.append(cancel, submit);
    dialog.append(element('h2', title), element('p', message), status, actions);
    document.body.append(dialog);
    dialog.addEventListener('close', () => dialog.remove(), { once: true });
    dialog.addEventListener('cancel', (e) => {
      if (submit.disabled) e.preventDefault();
    });
    dialog.showModal();
  }
  $('conversion-clear-history').onclick = () =>
    confirmAction(
      t('Clear all history?'),
      t('This clears all completed entries, including those outside the filter. Media files are kept.'),
      'Clear history',
      async () => {
        const result = await api('conversions/history/clear', {});
        $('conversion-history-state').textContent = t(
          '{count} entries removed from history. Media files are kept.',
          { count: result.cleared },
        );
        await refresh();
      },
    );

  async function removeCopy(job) {
    await MediaSeedCopyRemoval.open(job, refresh);
  }
  async function removeOriginal(job) {
    const dialog = element('dialog', undefined, 'media-conversion-dialog conversion-remove-dialog');

    const status = element('p', t('Checking the original and the converted copy…'));
    status.setAttribute('role', 'status');
    const content = element('div'),
      close = dialogHeader(dialog, 'Remove original');
    let sending = false;
    let statusTimer, startedAt;
    const progress = element('div', undefined, 'conversion-removal-progress'),
      steps = element('ol'),
      updated = element('p', undefined, 'muted');
    progress.hidden = true;
    progress.append(steps, updated);
    const updateNow = btn('Refresh status', () => void poll());
    updateNow.hidden = true;
    function showProgress(result) {
      startedAt = result.requestedAt || startedAt || Date.now() / 1000;
      const done = result.status === 'removed',
        clientGone = done || ['files', 'storage'].includes(result.phase);
      status.textContent = t(result.message);
      progress.hidden = false;
      updateNow.hidden = done;
      steps.replaceChildren(
        element(
          'li',
          clientGone
            ? t('Torrent removed from the client ✓')
            : t('Waiting for confirmation from the torrent client…'),
        ),
        element(
          'li',
          done
            ? t('All original files have been removed ✓')
            : result.phase === 'storage'
              ? t('Storage check needs attention')
              : result.phase === 'files'
                ? t('{left} of {total} original files remain', {
                    left: result.remainingFiles,
                    total: result.totalFiles,
                  })
                : t('Waiting to check original files…'),
        ),
      );
      const elapsed = Math.max(0, Math.round((result.removedAt || Date.now() / 1000) - startedAt));
      const time = new Date(
        (result.checkedAt || result.removedAt || Date.now() / 1000) * 1000,
      ).toLocaleTimeString(locale());
      updated.textContent =
        t(done ? 'Finished at {time}' : 'Checked at {time}', { time }) +
        ' · ' +
        t('{elapsed} s since request', { elapsed }) +
        (!done && elapsed >= 30
          ? ' · ' + t('Taking longer than usual. Checks will continue without submitting another request.')
          : '');
      close.textContent = done ? t('Finished') : t('Close');
    }
    async function poll() {
      clearTimeout(statusTimer);
      if (!dialog.open) return;
      updateNow.disabled = true;
      try {
        const result = await api('conversions/' + job.id + '/original');
        if (!dialog.open) return;
        if (!['pending', 'removed'].includes(result.status)) {
          status.textContent = t('No removal is in progress. Close and reopen the review to try again.');
          return;
        }
        showProgress(result);
        if (result.status === 'pending') statusTimer = setTimeout(poll, 2000);
        else if (result.status === 'removed') void refresh();
      } catch (error) {
        if (!dialog.open) return;
        status.textContent = t('Could not check status. {reason} The removal will not be submitted again.', {
          reason: error.message,
        });
        updateNow.hidden = false;
        statusTimer = setTimeout(poll, 4000);
      } finally {
        updateNow.disabled = false;
      }
    }
    dialog.append(content, status, progress, updateNow);
    document.body.append(dialog);
    dialog.addEventListener(
      'close',
      () => {
        clearTimeout(statusTimer);
        dialog.remove();
      },
      { once: true },
    );
    dialog.addEventListener('cancel', (e) => {
      if (sending) e.preventDefault();
    });
    dialog.showModal();
    try {
      let plan = await api('conversions/' + job.id + '/original');
      while (dialog.open && plan.status === 'checking') {
        status.textContent = t('Checking the converted copy against the upload · {percent}%. You can close this window. Nothing will be deleted.', { percent: plan.percent });
        await new Promise(resolve => setTimeout(resolve, 5000));
        if (!dialog.open) return;
        plan = await api('conversions/' + job.id + '/original');
      }
      if (!dialog.open) return;
      if (plan.status !== 'ready') {
        showProgress(plan);
        if (plan.status === 'pending') void poll();
        return;
      }
      content.append(
        element('h3', plan.name),
        element(
          'p',
          t(
            'MediaSeed stops seeding the original, removes the torrent from the client and permanently deletes its files.',
          ),
        ),
      );
      if (plan.seed) {
        const { seconds, ratio, target } = plan.seed;
        const number = (v) => v.toLocaleString(MediaAppI18n.locale(), {maximumFractionDigits: 3});
        const proof = seconds >= 180000
          ? t('Seeding goal met · {hours} of 50 hours', {hours: number(Math.floor(seconds / 3600))})
          : t('Seeding goal met · credited ratio {ratio} of {target}', {ratio: number(ratio), target: number(target)});
        content.append(element('p', proof, 'conversion-saving'));
        if (plan.seed.rule) content.append(element('p', t('The additional cleanup goal is also met.'), 'muted'));
      }
      content.append(
        element('p', plan.sourceFolder, 'conversion-path'),
        element('p', t('{count} files', { count: plan.fileCount }) + ' · ' + bytes(plan.deleteBytes)),
      );
      const files = element('details');
      files.append(element('summary', t('Show original files')));
      const list = element('ul');
      for (const name of plan.files) list.append(element('li', name));
      if (plan.fileCount > plan.files.length)
        list.append(
          element('li', t('… and {count} more files', { count: plan.fileCount - plan.files.length })),
        );
      files.append(list);
      content.append(files);
      content.append(
        element(
          'p',
          t(
            'The converted copy and its source details are kept. You can prepare an upload and seed it later. If the copy is already seeding, it will continue.',
          ),
        ),
        element('p', plan.convertedFolder, 'conversion-path muted'),
      );
      const form = element('form'),
        label = element('label', undefined, 'conversion-remove-confirm'),
        check = element('input');
      check.type = 'checkbox';
      check.required = true;
      label.append(
        check,
        element(
          'span',
          t(
            'Stop seeding the original and delete all its files. I have checked the tracker seeding requirements.',
          ),
        ),
      );
      const submit = element('button', t('Remove original and files'));
      submit.type = 'submit';
      submit.className = 'danger';
      submit.disabled = true;
      check.onchange = () => {
        submit.disabled = !check.checked;
      };
      form.append(label, submit);
      content.append(form);
      status.textContent = t('This deletion cannot be undone.');
      form.onsubmit = async (e) => {
        e.preventDefault();
        if (!check.checked || sending) return;
        sending = true;
        submit.disabled = true;
        check.disabled = true;
        close.disabled = true;
        status.textContent = t('Stopping seeding and removing the original…');
        try {
          const result = await api('conversions/' + job.id + '/original/remove', {
            confirmed: true,
            confirmation: plan.confirmation,
          });
          showProgress(result);
          form.remove();
          void poll();
          void refresh();
        } catch (error) {
          status.textContent = t(error.message) + ' ' + t('Check the status before trying again.');
          form.remove();
          updateNow.hidden = false;
          void poll();
          void refresh();
        } finally {
          sending = false;
          close.disabled = false;
        }
      };
    } catch (error) {
      status.textContent = t(error.message);
    }
  }
  const stageLabels = {
    video: 'Encoding video',
    backup: 'Creating AC-3 backup',
    merge: 'Combining video and audio',
    metadata: 'Checking tracks and chapters',
    checkSource: 'Checking the original audio',
    checkDonor: 'Checking the added audio',
    checkCopy: 'Checking the copied audio',
  };
  function progress(card, job) {
    const value = Math.min(100, Math.max(0, Number(job.progress) || 0));
    const track = card.querySelector('.cv-meter progress');
    if (track.value !== value) track.value = value;
    card.querySelector('.cv-fill').style.transform = 'scaleX(' + value / 100 + ')';
    setText(card.querySelector('.cv-percent'), (Math.floor(value * 10) / 10).toLocaleString(locale()) + ' %');
    const now = latestJobs.serverTime || Date.now() / 1000;
    const stale = job.updated && now - job.updated > 30;
    const quiet = job.lastActivity && now - job.lastActivity > 60;
    const offline = !job.pcPhase && job.kind !== 'mux' && latestJobs.ready === false;
    const encoding = job.status === 'encoding' && !stale && !quiet && !offline;
    const amount = value => bytes(value).replace(/^(\d+)\.(\d+)/, (_,whole,part) =>
      Number(whole + '.' + part).toLocaleString(locale(), {maximumFractionDigits: 1}));
    const reading = job.stageTotal > 0 && job.stageBytes != null;
    const fraction = reading ? (100 * job.stageBytes) / job.stageTotal : job.stagePercent;
    const stage = card.querySelector('.cv-phase');
    const fresh = !stale && !quiet && !offline;
    const rate = fresh && reading && job.stageRate > 0 && job.stageBytes < job.stageTotal
      ? job.stageRate : null;
    const position = job.fileNumber;
    const nextFilm = position && position < job.fileCount && job.filmOrder?.[position];
    const next = job.kind === 'mux' || job.pcPhase ? '' :
      job.stage === 'checkSource' ? t('Next · Check the copied audio') :
      job.stage === 'checkCopy' && nextFilm
        ? t('Next · {film}', {film: MediaSeedFilms.name(nextFilm, '')}) :
      job.stage === 'checkCopy' && position === job.fileCount ? t('Next · Final checks') :
      job.stage === 'backup' ? t('Next · Combine video and audio') :
      job.stage === 'merge' ? t('Next · Tracks and chapters') :
      job.stage === 'video' ? t('Audio and checks follow the video') : '';
    setText(card.querySelector('.cv-next'), offline ? '' : next);
    const age = job.updated ? Math.max(0, Math.floor(now - job.updated)) : null;
    setText(card.querySelector('.cv-updated'), age == null || offline ? '' :
      age < 60 ? t('Updated {seconds} s ago', { seconds: age }) :
      t('Updated {time} ago', {time: duration(age)}));
    const label = job.kind === 'mux' && job.stage === 'checkSource' ? 'Checking the original file'
      : job.kind === 'mux' && job.stage === 'checkCopy' ? 'Checking the combined file'
      : job.stage === 'backup' && job.audioEac3 ? 'Creating E-AC-3 5.1' : stageLabels[job.stage] || phases[job.status];
    setText(stage.querySelector('span'), t(label));
    const percent = Math.max(0, Math.min(99.9, Math.floor((fraction || 0) * 10) / 10));
    setText(stage.querySelector('strong'), fraction == null ? '' : percent.toLocaleString(locale()) + ' %');
    const bar = stage.querySelector('progress');
    bar.hidden = fraction == null;
    const title = stage.closest('li')?.querySelector('.cv-film-title')?.textContent;
    bar.setAttribute('aria-label', title ? title + ' · ' + t(label) : t(label));
    bar.value = percent;
    setText(card.querySelector('.cv-speed'), [
      reading ? t('Read {position} of {size}', {position: amount(job.stageBytes), size: amount(job.stageTotal)}) : '',
      rate ? amount(rate) + '/s' : '',
      rate ? t('About {time} left in this step', {time: duration((job.stageTotal - job.stageBytes) / rate)}) : '',
      encoding && !title ? job.worker : '',
      encoding && job.fps ? job.fps.toLocaleString(locale()) + ' fps' : '',
      encoding && job.etaSeconds > 0 ? t('About {time} left in this step', { time: duration(job.etaSeconds) }) : '',
    ].filter(Boolean).join(' · '));
    setText(card.querySelector('.cv-file'), job.film?.displayTitle && job.kind !== 'mux' ? '' : job.currentFile || '');
    const note = card.querySelector('.cv-stale');
    note.hidden = !(offline || quiet || stale);
    setText(note, offline ? t('Conversion worker unavailable')
      : quiet ? t('No measured progress for {time}', {time: duration(now - job.lastActivity)})
      : t('Server responding. Waiting for the next job update.'));
  }
  function jobSignature({ updated, progress, fps, speed, etaSeconds, currentFile, worker,
    stage, stageBytes, stageTotal, stageRate, stagePercent, lastActivity, ...stable }) {
    return stable;
  }
  function jobCard(job) {
    const card = element('article', undefined, 'conversion-job');
    card.dataset.job = job.id;
    const finished = ['complete', 'error', 'cancelled'].includes(job.status),
      deleted = job.convertedRemoval?.status === 'removed',
      deleting = job.convertedRemoval?.status === 'pending';
    const heading = element('div', undefined, 'conversion-job-heading');
    const named = job.kind !== 'mux' && job.film?.displayTitle;
    const headline = element('h3', named ? MediaSeedFilms.name(job.film, job.name) : job.name);
    if (named && job.film.cover) headline.prepend(MediaSeedFilms.art(job.film));
    heading.append(headline);
    card.append(heading);
    const mux = job.kind === 'mux';
    if (finished) {
      card.classList.add('conversion-history-row');
      const group = historyGroup(job),
        label =
          group === 'issues'
            ? t(phases[job.status])
            : mux && group === 'kept'
              ? t('Originals kept · mux')
              : t(historyGroups[group]);
      heading.append(element('span', label, 'conversion-history-badge conversion-history-' + group));
    }
    const metadata = element(
      'p',
      [
        job.cancelling ? t('Cancelling…') : activePhases.includes(job.status) ? '' : t(phases[job.status] || job.status),
        mux ? t('Mux without re-encoding') : job.bitrate + ' Mbit/s',
        job.fileNumber && job.fileCount > 1 && activePhases.includes(job.status)
          ? t('Video {number} of {count}', {number: job.fileNumber, count: job.fileCount})
          : mux || job.fileCount === 1 ? t('1 video') : t('{count} videos', { count: job.fileCount }),
        !mux && job.releaseTag ? t('Tag · {tag}', {tag: job.releaseTag}) : '',
        job.queuePosition ? t('Place {count} in queue', { count: job.queuePosition }) : '',
      ]
        .filter(Boolean)
        .join(' · '),
      'muted cv-meta',
    );
    if (!finished) card.append(metadata);
    if (activePhases.includes(job.status)) {
      card.classList.add('conversion-running');
      const meter = element('div', undefined, 'cv-meter'),
        track = element('progress', undefined, 'cv-sr');
      track.max = 100;
      track.value = 0;
      track.setAttribute('aria-label', t('Conversion progress'));
      const visual = element('div', undefined, 'cv-track');
      visual.setAttribute('aria-hidden', 'true');
      visual.append(element('span', undefined, 'cv-fill'));
      const overall = job.fileNumber && job.fileCount > 1 && !mux && !job.pcPhase
        ? t('Overall · {done} of {total} verified', {done:job.fileNumber - 1, total:job.fileCount})
        : t('Overall');
      meter.append(element('span', overall, 'muted'), visual, track, element('strong', undefined, 'cv-percent'));
      const stage = element('div', undefined, 'cv-phase');
      const stageBar = element('progress');
      stageBar.max = 100;
      stage.append(element('span'), element('strong'), stageBar);
      card.append(
        meter,
        stage,
        element('p', undefined, 'cv-speed'),
        element('p', undefined, 'cv-next muted'),
        element('p', undefined, 'cv-updated muted'),
        element('p', undefined, 'cv-file conversion-path muted'),
        element('p', undefined, 'cv-stale muted'),
      );
    }
    if (job.pcPhase) window.MediaSeedPCs?.describe(card, job);
    const details = element('details', undefined, 'conversion-job-details');
    details.append(element('summary', t('Details and location')));
    if (finished) details.append(metadata);
    const location = (label, text) => {
      const row = element('p', undefined, 'conversion-path cv-location');
      row.append(element('strong', label), element('span', text));
      details.append(row);
    };
    if (job.outputFile && !mux) {
      location(job.status === 'complete' ? t('Converted filename') : t('Planned filename'), job.outputFile);
    }
    if (appRole === 'administrator' && job.status === 'complete' && job.sourceNfos?.length) {
      job.sourceNfos.forEach((name, index) => {
        const link = element('a', t('Download original NFO · {name}', { name }), 'conversion-path');
        link.href = '/api/conversions/' + encodeURIComponent(job.id) + '/source-nfo/' + index;
        link.download = name;
        const row = element('p');
        row.append(link);
        details.append(row);
      });
    }
    details.open = expanded.has(job.id);
    details.addEventListener('toggle', () => {
      if (!details.isConnected) return;
      if (details.open) expanded.add(job.id);
      else expanded.delete(job.id);
    });
    if (mux)
      details.append(
        element(
          'p',
          t('Audio: {audio} · From: {name}', { audio: job.muxAudio, name: job.donorName }),
          'conversion-path muted',
        ),
      );
    else
      details.append(
        element(
          'p',
          MediaSeedConversionOptions.summary(job.options) +
            (job.audioAc3 ? ' · ' + t('Additional AC-3') : '') +
            (Object.keys(job.audioTracks || {}).length ? ' · ' + t('Custom audio tracks') : ''),
          'muted',
        ),
      );
    if (!mux && job.audioVerified) {
      details.append(element('p', t(job.audioEac3 ? 'Original audio verified · E-AC-3 backups added {count}' : 'Original audio verified · AC-3 backups added {count}', {count: job.backupCount})));
      for (const [i, stats] of (job.measured || []).entries()) {
        const rate = MediaSeedConversionOptions.mbps;
        const name = MediaSeedFilms.name(job.filmOrder?.[i], String(i + 1));
        details.append(element('p', (job.fileCount > 1 ? name + ' · ' : '') +
          t('Video {from} → {to} Mbit/s · Total {total} Mbit/s', {
            from: rate(stats.sourceVideoBps), to: rate(stats.videoBps), total: rate(stats.totalBps),
          }) + (stats.backupAdded ? (job.audioEac3 ? ' · + E-AC-3 5.1' : ' · + ' + (stats.backupLabel || 'AC-3 5.1')) : ''), 'muted'));
      }
    }
    if (named) location(t('Source name'), job.name);
    if (!mux && job.filmOrder?.length > 1) {
      const order = element('ol', undefined, 'cv-job-order');
      order.setAttribute('aria-label', t('Video order'));
      const running = activePhases.includes(job.status) && !job.pcPhase &&
        job.fileNumber > 0 && job.fileNumber <= job.filmOrder.length;
      if (running) order.classList.add('cv-film-list');
      job.filmOrder.forEach((film, i) => {
        const name = MediaSeedFilms.name(film, t('Video {number} of {count}', {number:i+1, count:job.fileCount}));
        const item = element('li');
        if (running) {
          const current = i + 1 === job.fileNumber;
          const verified = i + 1 < job.fileNumber;
          const index = element('span', String(i + 1), 'cv-film-index');
          index.setAttribute('aria-hidden', 'true');
          item.append(index, element('span', name, 'cv-film-title'));
          if (current) {
            item.setAttribute('aria-current', 'step');
            const phase = card.querySelector('.cv-phase');
            phase.querySelector('span').classList.add('cv-order-state');
            item.append(phase, card.querySelector('.cv-speed'), card.querySelector('.cv-next'),
              card.querySelector('.cv-stale'));
          } else {
            if (verified) item.classList.add('cv-verified');
            item.append(element('span', verified ? '100 % · ' + t('Verified') : t('Waiting'), 'cv-order-state'));
          }
        } else item.textContent = name;
        order.append(item);
      });
      if (job.fileCount > job.filmOrder.length) order.append(element('li', '…'));
      if (running) card.querySelector('.cv-updated').before(order);
      else details.append(order);
    }
    if (named) MediaSeedFilms.credit(details, job.film);
    location(t('Output folder'), job.outputFolder || job.destination);
    if (job.originalRemoval?.message)
      details.append(
        element(
          'p',
          job.originalRemoval.message,
          job.originalRemoval.status === 'removed' ? 'conversion-saving' : 'muted',
        ),
      );
    if (job.status === 'complete' && !deleted && !mux)
      card.append(
        element(
          'p',
          t(
            job.originalRemoval?.status === 'removed'
              ? 'Saved compared with the original: {size}'
              : 'Potential savings after removing the original: {size}',
            { size: bytes(job.potentialSavingBytes) },
          ),
          'conversion-saving',
        ),
      );
    if (deleted)
      card.append(
        element(
          'p',
          t(
            job.originalRemoval?.status === 'removed'
              ? 'The original and converted copy have been deleted.'
              : 'The converted copy has been deleted. This did not delete the original.',
          ),
          'muted',
        ),
      );
    if (job.error) card.append(element('p', t(job.error), 'error'));
    const actions = element('div', undefined, 'conversion-job-actions');
    let extra;
    if (job.status === 'complete' && mutate() && !deleted) {
      if (!deleting)
        actions.append(
          btn('Prepare upload', () =>
            window.dispatchEvent(new CustomEvent('uploader-open', { detail: { conversion: job.id } })),
          ),
        );
      if (job.originalRemoval?.status === 'pending')
        actions.append(btn('Show removal status', () => removeOriginal(job)));
      const group = element('div', undefined, 'cv-more-actions');
      if (
        !deleting &&
        job.kind !== 'library' &&
        !mux &&
        !['pending', 'removed'].includes(job.originalRemoval?.status)
      ) {
        const remove = btn('Remove original', () => removeOriginal(job));
        remove.className = 'danger';
        group.append(remove);
      }
      if (!mux && job.originalRemoval?.status !== 'pending') {
        const discard = btn(deleting ? 'Resume deleting copy' : 'Delete converted copy', () =>
          removeCopy(job),
        );
        discard.className = 'danger conversion-discard';
        if (deleting) actions.append(discard);
        else group.append(discard);
      }
      if (group.children.length) {
        let more;
        function disclose(show) {
          group.hidden = !show;
          more.setAttribute('aria-expanded', String(show));
        }
        more = btn('More', () => disclose(group.hidden));
        more.className = 'cv-more';
        more.setAttribute('aria-label', t('More actions for {name}', { name: job.name }));
        group.id = 'conversion-files-' + job.id;
        group.setAttribute('role', 'group');
        group.setAttribute('aria-label', t('Manage files'));
        more.setAttribute('aria-controls', group.id);
        disclose(false);
        card.addEventListener('keydown', (event) => {
          if (event.key === 'Escape' && !group.hidden) {
            event.preventDefault();
            disclose(false);
            more.focus();
          }
        });
        actions.append(more);
        extra = group;
      }
    }
    if (mutate() && !['complete', 'cancelled'].includes(job.status)) {
      const cancel = btn(job.cancelling ? 'Cancelling…' : 'Cancel', () =>
        confirmAction(
          t('Cancel conversion?'),
          t('This stops the job for {name}. The original is kept.', { name: job.name }),
          'Cancel job',
          async () => {
            await api('conversions/' + job.id + '/cancel', {});
            await refresh();
          },
        ),
      );
      cancel.disabled = !!job.cancelling;
      cancel.classList.add('cv-cancel');
      actions.append(cancel);
    }
    if (actions.children.length) card.append(actions);
    card.append(details);
    if (extra) card.append(extra);
    return card;
  }
  function jobs(result) {
    latestJobs = result;
    const rows = result.jobs || [],
      state = $('conversion-page-state');
    state.dataset.ready = String(Boolean(result.ready));
    setText(
      state,
      result.ready ? t('Server ready · NVIDIA HEVC') : t(result.reason || 'Conversion worker unavailable'),
    );
    const active = rows.filter((j) => activePhases.includes(j.status)),
      queued = rows.filter((j) => j.status === 'queued').sort((a, b) => a.queuePosition - b.queuePosition);
    const finished = rows.filter((j) => !activePhases.includes(j.status) && j.status !== 'queued');
    setText($('conversion-work-count'), active.length + queued.length);
    $('conversion-work-count').hidden = active.length + queued.length === 0;
    setText($('cv-active-count'), active.length);
    setText($('cv-wait-count'), queued.length);
    setText($('conversion-history-count'), finished.length);
    const filters = $('conversion-history-filters'),
      clear = $('conversion-clear-history');
    clear.hidden = !mutate() || !finished.length;
    const query = $('conversion-history-search').value.trim().toLocaleLowerCase();
    const matching = finished.filter((j) => MediaSeedFilms.matches(j, query));
    for (const [key, label] of Object.entries(historyGroups)) {
      const count = matching.filter((j) => key === 'all' || historyGroup(j) === key).length;
      let option = filters.querySelector('[value="' + key + '"]');
      if (!option) {
        option = new Option('', key);
        filters.add(option);
      }
      setText(option, t(label) + ' (' + count + ')');
    }
    if (filters.value !== historyFilter) filters.value = historyFilter;
    const history = matching.filter((j) => historyFilter === 'all' || historyGroup(j) === historyFilter);
    const complete = history.filter((j) => j.status === 'complete');
    const potential = complete
      .filter(
        (j) =>
          j.kind !== 'mux' &&
          !['removed', 'pending'].includes(j.convertedRemoval?.status) &&
          j.originalRemoval?.status !== 'removed',
      )
      .reduce((n, j) => n + (j.potentialSavingBytes || 0), 0);
    setText(
      $('conversion-summary'),
      history.length
        ? t('{count} complete · {size} potential savings', { count: complete.length, size: bytes(potential) })
        : '',
    );
    const historyEmpty = query
      ? t('No films match your search in this group.')
      : historyFilter === 'all'
        ? t('No history yet.')
        : t('No entries with this status.');
    for (const [id, list, empty] of [
      ['conversion-active', active, t('No active conversion.')],
      ['conversion-queue', queued, t('The queue is empty. Choose a film under Find films or Library.')],
      ['conversion-completed', history, historyEmpty],
    ]) {
      paged(id, list, jobCard, empty, jobSignature);
    }
  }
  function adviceCard(row) {
    const card = element('article', undefined, 'conversion-advice-row'),
      key = row.hash + ':' + row.index;
    const label = element(mutate() ? 'label' : 'div', undefined, 'conversion-pick');
    if (mutate()) {
      const check = element('input');
      check.type = 'checkbox';
      check.checked = selected.has(key);
      check.onchange = () => {
        if (check.checked) selected.set(key, row);
        else selected.delete(key);
        selectionVersion++;
        selection();
      };
      label.append(check);
    }
    label.append(MediaSeedFilms.label(row.film, row.title, row.duration ? duration(row.duration) : ''));
    const sizes = element('div', undefined, 'cv-sizes');
    sizes.append(
      element(
        'span',
        bytes(row.originalBytes) + ' → ' + t('approx. {size}', { size: bytes(row.estimatedBytes) }),
        'muted',
      ),
      element('strong', t('Save about {size}', { size: bytes(row.savingBytes) }), 'conversion-saving'),
    );
    const details = element('details', undefined, 'cv-estimate');
    details.append(
      element('summary', t('File and estimate')),
      element('p', row.name, 'conversion-path muted'),
      element(
        'p',
        (row.codec?.toUpperCase() || 'Video') +
          ' → H.265 · ' +
          t('{current} Mbit/s total → {target} Mbit/s video', {
            current: row.currentMbps,
            target: row.targetMbps,
          }),
      ),
      element(
        'p',
        t('Potential savings: {range}', {
          range: bytes(row.savingLowBytes) + '–' + bytes(row.savingHighBytes),
        }),
      ),
    );
    if (row.film && row.title !== row.name) {
      details.querySelector('summary').after(element('p', row.title, 'conversion-path muted'));
    }
    MediaSeedFilms.credit(details, row.film);
    card.append(label, sizes, details);
    if (mutate()) {
      const edit = btn('Settings', () =>
        window.dispatchEvent(
          new CustomEvent('conversion-open', {
            detail: {
              hash: row.hash,
              indexes: [row.index],
              bitrate: Number($('conversion-advice-rate').value),
            },
          }),
        ),
      );
      edit.setAttribute('aria-haspopup', 'dialog');
      edit.setAttribute('aria-label', t('Settings for {name}', { name: MediaSeedFilms.name(row.film, row.title) }));
      card.append(edit);
    }
    return card;
  }
  function recommendations(result) {
    latestAdvice = result;
    const query = $('conversion-advice-search').value.trim().toLocaleLowerCase();
    const choices = (result.rows || []).filter((r) => r.recommended),
      valid = new Map(choices.map((r) => [r.hash + ':' + r.index, r]));
    for (const key of selected.keys()) {
      if (!valid.has(key) || !mutate()) selected.delete(key);
      else selected.set(key, valid.get(key));
    }
    $('conversion-analyze').hidden = !mutate();
    $('conversion-analyze').classList.toggle('primary', !choices.length && !result.pending);
    const state = $('conversion-analysis-state');
    state.classList.remove('error');
    setText(
      state,
      !result.scanned
        ? ''
        : [
            t('{count} video files', { count: result.total || 0 }),
            result.pending ? t('{count} awaiting metadata', { count: result.pending }) : '',
            t('{count} recommended', { count: choices.length }),
            result.errors ? t('{count} could not be analyzed', { count: result.errors }) : '',
            result.truncated ? t('Limited to the largest torrents') : '',
          ]
            .filter(Boolean)
            .join(' · '),
    );
    setText($('conversion-find-count'), choices.length);
    const filtered = MediaSeedFilms.ordered(
      choices.filter((row) => MediaSeedFilms.matches(row, query)),
      $('conversion-advice-sort').value,
    );
    const empty = query
      ? 'No films match your search.'
      : result.pending
        ? 'The server is analyzing films…'
        : result.scanned
          ? 'No films could save at least 15% and 1 GiB. Try a lower bitrate.'
          : mutate()
            ? 'Find suggestions checks finished downloads. Choose what to convert after the scan.'
            : 'Ask an administrator to scan completed downloads.';
    paged('conversion-recommendations', filtered, adviceCard, t(empty));
    selection();
  }
  function selection() {
    const rows = [...selected.values()],
      show = mutate() && rows.length > 0;
    $('cv-selection').hidden = !show;
    $('conversion-queue-selected').disabled = !show;
    setText(
      $('cv-selected'),
      t(rows.length === 1 ? '1 selected' : '{count} selected', { count: rows.length }),
    );
    setText($('cv-saving'), t('Save ~{size}', { size: bytes(rows.reduce((n, r) => n + r.savingBytes, 0)) }));
    for (const row of $('conversion-recommendations').querySelectorAll('article')) {
      const check = row.querySelector('input');
      if (check) check.checked = selected.has(row.dataset.item);
    }
  }
  $('cv-clear').onclick = () => {
    const first =
      $('conversion-recommendations').querySelector('input:checked') || $('conversion-advice-search');
    selected.clear();
    selectionVersion++;
    selection();
    first.focus();
  };

  function failure(status, error, label) {
    status.classList.add('error');
    setText(status, t(label, { reason: t(error.message) }));
  }
  function resetScope() {
    // Nothing selected, expanded or filtered is shared between signed-in users.
    const key = JSON.stringify([signedInScope, appRole, locale()]);
    if (identity === key) return;
    if (identity !== undefined) {
      selected.clear();
      selectionVersion++;
      expanded.clear();
      latestJobs = latestAdvice = null;
      for (const [id, state] of pages) {
        $(id).replaceChildren();
        state.pager.remove();
      }
      pages.clear();
      historyFilter = 'all';
      $('conversion-advice-sort').value = 'pack';
      $('conversion-history-search').value = $('conversion-advice-search').value = '';
      $('conversion-history-filters').replaceChildren();
      $('conversion-history-state').textContent = '';
      for (const id of [
        'conversion-find-count',
        'conversion-work-count',
        'conversion-history-count',
        'conversion-summary',
      ])
        $(id).textContent = '';
      $('conversion-clear-history').hidden = true;
      selection();
      view('find');
    }
    identity = key;
    $('conversion-analyze').hidden = !mutate();
  }
  async function refresh() {
    clearTimeout(timer);
    if (page.hidden) return;
    if (running) {
      queuedRefresh = true;
      return;
    }
    running = true;
    const version = selectionVersion,
      rate = $('conversion-advice-rate').value,
      scope = identity;
    const state = $('conversion-page-state'),
      advice = $('conversion-analysis-state');
    try {
      const [result, rows] = await Promise.allSettled([
        api('conversions'),
        api('conversions/recommendations?bitrate=' + rate),
      ]);
      if (page.hidden || scope !== identity) return;
      if (result.status === 'fulfilled') {
        state.classList.remove('error');
        jobs(result.value);
      } else {
        state.dataset.ready = 'false';
        failure(state, result.reason, 'Could not update conversions: {reason}');
      }
      if (version === selectionVersion && rate === $('conversion-advice-rate').value) {
        if (rows.status === 'fulfilled') recommendations(rows.value);
        else failure(advice, rows.reason, 'Could not load suggestions: {reason}. Try Refresh.');
        $('conversion-recommendations').removeAttribute('inert');
        $('conversion-recommendations').removeAttribute('aria-busy');
      }
    } catch (e) {
      state.dataset.ready = 'false';
      failure(state, e, 'Could not update conversions: {reason}');
    } finally {
      running = false;
      const again = queuedRefresh;
      queuedRefresh = false;
      if (!page.hidden) {
        if (again) void refresh();
        else timer = setTimeout(refresh, 3000);
      }
      if (!again) $('conversion-refresh').removeAttribute('aria-busy');
    }
  }
  $('conversion-refresh').onclick = () => {
    $('conversion-refresh').setAttribute('aria-busy', 'true');
    void refresh();
  };
  $('conversion-advice-rate').onchange = () => {
    selected.clear();
    selectionVersion++;
    selection();
    latestAdvice = null;
    firstPage('conversion-recommendations');
    $('conversion-analysis-state').textContent = t('Updating estimates…');
    const list = $('conversion-recommendations');
    list.replaceChildren();
    list.setAttribute('aria-busy', 'true');
    list.setAttribute('inert', '');
    $('conversion-find-count').textContent = '';
    const pager = pages.get(list.id)?.pager;
    if (pager) pager.hidden = true;
    void refresh();
  };
  $('conversion-analyze').onclick = async () => {
    const b = $('conversion-analyze');
    if (!mutate() || b.disabled) return;
    b.disabled = true;
    b.setAttribute('aria-busy', 'true');
    $('conversion-analysis-state').textContent = t('Finding completed films…');
    try {
      await api('conversions/analyze', {});
      await refresh();
    } catch (e) {
      $('conversion-analysis-state').textContent = t(e.message);
    } finally {
      b.disabled = false;
      b.removeAttribute('aria-busy');
    }
  };
  $('conversion-queue-selected').onclick = async () => {
    if (!selected.size || !mutate() || document.querySelector('dialog[open]')) return;
    const rate = Number($('conversion-advice-rate').value);
    const review = new Map(
      MediaSeedFilms.ordered([...selected.values()]).map((row) => [row.hash + ':' + row.index, row]),
    );
    const dialog = element('dialog', undefined, 'media-conversion-dialog cv-editor');
    const close = dialogHeader(dialog, 'Review selection');
    const status = notice();
    setText(status, t('Loading…'));
    dialog.append(status);
    document.body.append(dialog);
    dialog.addEventListener('close', () => dialog.remove(), { once: true });
    dialog.showModal();
    try {
      const [storage, preferences, worker] = await Promise.all([
        api('storage'),
        api('conversions/preferences'),
        api('conversions'),
      ]);
      if (!dialog.open) return;
      const form = element('form'),
        location = saveLocation(storage),
        tag = tagInput(preferences);
      const fields = element('div', undefined, 'cv-fields');
      fields.append(field('Save converted copies in', location), field('Your release tag', tag));
      const summary = element('details', undefined, 'cv-review'),
        list = element('ul');
      function updateList() {
        const rows = [...review.values()];
        const together = new Set(rows.map((row) => row.hash)).size < rows.length;
        if (rows.length === 1 || together) summary.open = true;
        summary.replaceChildren(
          element(
            'summary',
            t(rows.length === 1 ? '1 selected' : '{count} selected', { count: rows.length }) +
              ' · H.265 · ' +
              rate +
              ' Mbit/s',
          ),
          list,
        );
        if (together) list.before(element('p', t('Videos from the same download are converted in the order shown.'), 'muted'));
        list.replaceChildren(...rows.map((row) => {
          const item = element('li');
          if (row.film) item.append(MediaSeedFilms.label(row.film, row.title));
          else item.textContent = row.name || row.title;
          item.title = row.name || row.title;
          if (row.quality) item.append(element('p', MediaSeedConversionOptions.qualityLine(row.quality, rate), 'cv-quality'));
          return item;
        }));
      }
      updateList();
      const submit = element('button', t('Add to queue'), 'primary');
      submit.type = 'submit';
      form.append(summary, element('p', t('Creates a lossy copy. Originals keep seeding.'), 'muted'), fields);
      form.append(element('p', MediaSeedConversionOptions.targetNote(rate), 'muted'));
      const options = MediaSeedConversionOptions.mount(form, preferences.options);
      let sending = false,
        timer,
        ready = false;
      function updateSubmit(value) {
        ready = value.ready && value.capabilities?.includes('conversion-options-v1');
        const reason = ready
          ? destinationNotice(location)
          : t(
              value.reason ||
                'Update the conversion worker before using conversion options. Existing jobs are preserved.',
            );
        setText(status, reason);
        submit.disabled = !!reason;
        if (!ready) timer = setTimeout(checkWorker, 5000);
      }
      async function checkWorker() {
        if (!dialog.open || sending) return;
        let value;
        try {
          value = await api('conversions');
        } catch (error) {
          value = { ready: false, reason: error.message };
        }
        if (dialog.open) updateSubmit(value);
      }
      dialog.addEventListener('close', () => clearTimeout(timer), { once: true });
      location.onchange = () => {
        if (ready) {
          setText(status, destinationNotice(location));
          submit.disabled = !location.value;
        }
      };
      form.append(status, footer(submit));
      dialog.append(form);
      updateSubmit(worker);
      dialog.addEventListener('cancel', (event) => {
        if (sending) event.preventDefault();
      });
      form.onsubmit = async (event) => {
        event.preventDefault();
        if (sending || submit.disabled || !mutate()) return;
        sending = true;
        submit.disabled = close.disabled = location.disabled = tag.disabled = true;
        const groups = new Map();
        for (const row of review.values()) {
          if (!groups.has(row.hash)) groups.set(row.hash, []);
          groups.get(row.hash).push(row.index);
        }
        const policy = options.value();
        form.querySelector('.conversion-options').disabled = true;
        let count = 0;
        const failures = [];
        submit.textContent = t('Adding…');
        for (const [hash, indexes] of groups) {
          try {
            await api('conversions', {
              torrent_hash: hash,
              indexes,
              bitrate: rate,
              location: location.value,
              folder: '',
              release_tag: tag.value,
              options: policy,
            });
            count += indexes.length;
            for (const index of indexes) {
              selected.delete(hash + ':' + index);
              review.delete(hash + ':' + index);
            }
          } catch (e) {
            failures.push(t(e.message));
          }
        }
        selectionVersion++;
        selection();
        void refresh();
        sending = false;
        close.disabled = location.disabled = tag.disabled = false;
        form.querySelector('.conversion-options').disabled = false;
        if (!failures.length) {
          dialog.close();
          view('queue', true);
          return;
        }
        updateList();
        feedback(
          status,
          t('{count} added · {remaining} remaining', { count, remaining: review.size }) +
            ' · ' +
            failures.join(' · '),
        );
        submit.textContent = t('Retry remaining');
        submit.disabled = false;
      };
    } catch (e) {
      status.textContent = t(e.message);
    }
  };
  function activate() {
    if (page.hidden) {
      clearTimeout(timer);
      return;
    }
    resetScope();
    onLayout();
    void refresh();
  }
  new MutationObserver(activate).observe(page, { attributes: true, attributeFilter: ['hidden'] });
  window.addEventListener('conversion-refresh', () => void refresh());
  if (!page.hidden) activate();
})();
