// Only the view is resumable. A new login must fetch a new queue and VPN evidence.
(() => {
  const name = 'mediaseed.return.v1';
  const fields = ['search','filter','source-filter','tracker-filter','sort','sort-direction','page-size'];
  const actions = 'button,summary,a,input,select';
  const positions = new Map();
  let key, pending, leaving = false, started = false, lastView = 'downloads';
  const get = id => document.getElementById(id);
  const tab = id => [...document.querySelectorAll('[data-view]')].find(item => item.dataset.view === id && !item.hidden);
  function discard() {
    try { sessionStorage.removeItem(name); } catch {}
    pending = null;
    positions.clear();
  }
  async function importKey(value) {
    if (!value || !crypto.subtle) return null;
    const bytes = Uint8Array.from(atob(value), c => c.charCodeAt(0));
    return crypto.subtle.importKey('raw', bytes, 'AES-GCM', false, ['encrypt','decrypt']);
  }
  function position() {
    const active = document.activeElement;
    const row = active?.closest('#torrents [data-hash]');
    const items = [...get('torrents').children];
    return { top: scrollY, focus: fields.includes(active?.id) ? active.id : null,
      row: items.indexOf(row), button: row ? [...row.querySelectorAll(actions)].indexOf(active) : -1 };
  }
  // Keep the search identity only in memory. An account login never replays a query.
  function searchAnchor() {
    for (const node of get('public-search-results')?.children || []) {
      const rect = node.getBoundingClientRect();
      if (rect.bottom <= 70 || rect.top >= innerHeight) continue;
      const list = node.querySelector('.result-file-list');
      return {key:node.resultKey, y:rect.top, scroll:list?.scrollTop};
    }
  }
  function restore(pos, id) {
    if (!pos) return;
    requestAnimationFrame(() => {
      if (leaving || get(id)?.hidden || document.querySelector('dialog[open]')) return;
      let target;
      if (id === 'downloads') {
        if (fields.includes(pos.focus)) {
          target = get(pos.focus);
          if (target?.closest('#torrent-filters[hidden]')) get('show-torrent-filters')?.click();
          const options = target?.closest('.seed-list-options');
          if (options) options.open = true;
        } else if (pos.row >= 0 && pos.button >= 0)
          target = get('torrents').children[pos.row]?.querySelectorAll(actions)[pos.button];
      }
      const selected = target || tab(id);
      const focus = selected?.closest('#app-more-panel[hidden]') ? document.querySelector('.app-navigation-toggle') : selected;
      focus?.focus({preventScroll:true});
      let top = Number(pos.top) || 0;
      if (id === 'torrent-search' && pos.anchor) {
        const row = [...get('public-search-results').children].find(n => n.resultKey === pos.anchor.key);
        if (row) {
          top = scrollY + row.getBoundingClientRect().top - pos.anchor.y;
          const list = row.querySelector('.result-file-list');
          if (list && pos.anchor.scroll != null) list.scrollTop = pos.anchor.scroll;
        }
      }
      scrollTo({top:Math.max(0,top), behavior:'instant'});
    });
  }
  document.addEventListener('click', event => {
    const next = event.target.closest?.('[data-view]')?.dataset.view;
    if (!started || !next || next === lastView || leaving) return;
    const previous = positions.get(lastView);
    // Pointer focus has already moved to the tab when the click fires.
    const here = position();
    if (lastView === 'torrent-search') here.anchor = searchAnchor();
    positions.set(lastView, previous && lastView === 'downloads' ? {...previous, top:here.top} : here);
    lastView = next;
    restore(positions.get(next) || {top:0}, next);
  }, true);
  document.addEventListener('focusin', e => {
    if (started && !leaving && !e.target.closest('[data-view],dialog') && e.target.closest('.view'))
      positions.set(lastView, position());
  });
  async function expire(allowResume = true) {
    if (leaving || !started) return;
    leaving = true;
    const values = Object.fromEntries(fields.map(id => [id, get(id)?.value?.slice(0,500)]));
    const view = { at:Date.now(), view:lastView, values, page:torrentPage, position:position() };
    discard();
    // Hide the previous account before waiting for storage or navigation.
    for (const modal of document.querySelectorAll('dialog[open]')) modal.close();
    get('workspace').hidden = true;
    document.body.classList.remove('signed-in');
    get('session-loading').hidden = false;
    get('session-loading').textContent = t("Your session expired. Sign in again to continue.");
    try {
      if (allowResume && key) {
        const iv = crypto.getRandomValues(new Uint8Array(12));
        const cipher = await crypto.subtle.encrypt({name:'AES-GCM', iv}, key, new TextEncoder().encode(JSON.stringify(view)));
        sessionStorage.setItem(name, JSON.stringify({iv:[...iv], data:[...new Uint8Array(cipher)]}));
      }
    } catch { discard(); }
    finally { location.replace(location.pathname); }
  }
  async function enter(identity) {
    if (leaving) return;
    let saved;
    try { saved = sessionStorage.getItem(name); } catch {}
    discard();
    try {
      key = await importKey(identity.viewKey);
      if (key && saved && saved.length <= 64000) {
        const {iv, data} = JSON.parse(saved);
        const plain = await crypto.subtle.decrypt({name:'AES-GCM',iv:new Uint8Array(iv)}, key, new Uint8Array(data));
        const view = JSON.parse(new TextDecoder().decode(plain));
        const age = Date.now() - view.at;
        if (age >= 0 && age < 15 * 60 * 1000 && view.values) pending = view;
      }
    } catch { pending = null; } // Different account/role or invalid tab data.
    started = true;
  }
  function beforeRows() {
    if (!pending) return;
    globalThis.MediaSeedList?.syncTrackers();
    for (const field of fields) {
      const node = get(field), value = pending.values[field];
      if (!node || typeof value !== 'string') continue;
      if (field === 'search' || [...node.options].some(option => option.value === value)) node.value = value;
    }
    torrentPage = Number.isInteger(pending.page) ? Math.min(500,Math.max(1,pending.page)) : 1;
  }
  function afterRows() {
    if (!pending) return;
    const {view,position:pos} = pending;
    pending = null;
    const selected = tab(view);
    if (!selected) return;
    positions.set(view, pos);
    if (view === 'downloads') restore(pos,view);
    else selected.click();
  }
  globalThis.MediaSeedView = {enter, expire, discard, beforeRows, afterRows,
    active: () => started && !leaving,
    returning: () => { try { return !!sessionStorage.getItem(name); } catch { return false; } },
  };
})();
