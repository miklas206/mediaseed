/* Shared app shell. Account navigation inherits the Hub; pages remain app-owned. */
(() => {
  const root = document.documentElement, header = document.querySelector('.topbar');
  const nav = document.querySelector('#workspace > nav, #workspace .vpn-tabs');
  const settings = document.querySelector('#app-settings');
  if (!header || !nav || !settings) return;
  root.dataset.appKind = nav.querySelector('[data-view]') ? 'seed' : 'vpn';
  nav.classList.add('app-navigation');
  const paths = {
    downloads:'<path d="M12 3v12m-4-4 4 4 4-4M4 16v5h16v-5"/>',
    "torrent-search":'<circle cx="10.5" cy="10.5" r="6.5"/><path d="m16 16 5 5"/>',
    feeds:'<path d="M4 4a16 16 0 0 1 16 16M4 11a9 9 0 0 1 9 9"/><circle cx="5" cy="19" r="1"/>',
    'ratio-scout':'<path d="m3 17 6-6 4 4 8-10m-6 0h6v6"/>',
    trackers:'<rect x="3" y="4" width="18" height="6" rx="2"/><rect x="3" y="14" width="18" height="6" rx="2"/><path d="M7 7h.01M7 17h.01"/>',
    vpn:'<path d="m12 3 8 3v6c0 5-8 9-8 9s-8-4-8-9V6Z"/><path d="m8 12 3 3 5-6"/>',
    connection:'<path d="m12 3 8 3v6c0 5-8 9-8 9s-8-4-8-9V6Z"/><path d="m8 12 3 3 5-6"/>',
    apps:'<rect x="3" y="3" width="7" height="7" rx="1"/><rect x="14" y="3" width="7" height="7" rx="1"/><rect x="3" y="14" width="7" height="7" rx="1"/><rect x="14" y="14" width="7" height="7" rx="1"/>',
    cloudflare:'<path d="M6 18a4 4 0 0 1-1-8 7 7 0 0 1 13 1 3.5 3.5 0 0 1 0 7Z"/>'
  };
  const icon = path => {const holder=document.createElement('span');holder.className='app-nav-icon';holder.setAttribute('aria-hidden','true');holder.innerHTML=`<svg class="lucide" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">${path}</svg>`;return holder;};
  for(const button of nav.querySelectorAll('button')) {
    const label=document.createElement('span');label.className='app-nav-label';while(button.firstChild)label.append(button.firstChild);
    const name=button.dataset.view||button.dataset.vpnTab;
    const holder=icon(paths[name]||paths.apps);
    if(globalThis.MediaBrandIcons){
      const brandName = button.dataset.navMark || name;
      holder.replaceChildren(MediaBrandIcons.nav(brandName));holder.dataset.prisme=brandName;
      // Hydration may have run before the shell wrapped the button label.
      for(const duplicate of label.querySelectorAll('.prisme-nav-icon'))duplicate.remove();
    }
    button.append(holder,label);
  }
  const placeholder = document.createComment('app navigation'); nav.before(placeholder);
  const toggle = document.createElement('button'); toggle.type = 'button'; toggle.className = 'app-navigation-toggle';
  nav.id = 'app-navigation';
  const narrow = matchMedia('(max-width: 760px), (max-width: 1039px) and (max-height: 500px)');
  const pages = Array.from(nav.querySelectorAll('button[data-view]'));
  const panel = document.createElement('div');
  panel.id = 'app-more-panel';
  const shortcuts = document.createElement('section');
  shortcuts.id = 'app-view-shortcuts';
  shortcuts.hidden = true;
  const destinations = document.createElement('div');
  destinations.className = 'app-destinations';
  panel.append(shortcuts, destinations);
  const title = document.createElement('span');
  const section = document.createElement('small');
  const current = document.createElement('strong');
  title.className = 'app-menu-title';
  title.append(section, current);
  const mark = document.createElement('span');
  mark.className = 't-icon-swap';
  for (const [key, path] of [['a','<path d="M3 6h18M3 12h18M3 18h18"/>'], ['b','<path d="m6 6 12 12M6 18 18 6"/>']]) {
    const glyph = icon(path);
    glyph.classList.add('t-icon');
    glyph.dataset.icon = key;
    mark.append(glyph);
  }
  const menuIcon = icon('<path d="M4 6h16M4 12h16M4 18h16"/>');
  let compact = false;
  const control = document.createElement('label'); control.className = 'app-navigation-setting';
  const caption = document.createElement('span'), select = document.createElement('select');
  const choices = [['follow-hub','Follow MediaHub'],['sidebar','Sidebar'],['topbar','Top navigation'],['dock-top','Top dock'],['dock-bottom','Bottom dock'],['launcher','Compact menu']];
  for (const [value,label] of choices) {const option = new Option(label,value);option.dataset.label=label;select.append(option);}
  const note = document.createElement('small');
  note.id = 'app-navigation-note';
  note.className = 'muted';
  select.setAttribute('aria-describedby',note.id);
  control.append(caption,select);
  settings.querySelector('.app-settings-panel').append(control,note);
  const key = nav.querySelector('[data-view]') ? 'mediaseed.navigation.v1' : 'mediavpn.navigation.v1';
  let identity = globalThis.MediaAppIdentity || null, local = null, saving = false;
  try {local = localStorage.getItem(key);} catch {}
  const valid = value => choices.some(([id]) => id === value && id !== 'follow-hub');
  const text = value => globalThis.MediaAppI18n?.t(value) || value;
  // Share the original buttons between desktop and the phone menu. Background
  // refreshes can update titles and queue counts without recreating a focused item.
  function updateTitle() {
    const active = pages.find(page => page.getAttribute('aria-pressed') === 'true');
    const pageTitle = active?.querySelector('.app-nav-label')?.textContent.trim();
    const shortcut = shortcuts.hidden ? null : shortcuts.querySelector('[aria-current=page] .app-shortcut-label');
    const shortTitle = active?.dataset.view === 'torrent-search' ? text('Search') : pageTitle;
    const name = shortcut?.textContent || shortTitle || 'MediaSeed';
    const group = shortcut ? pageTitle : 'MediaSeed';
    if (section.textContent !== group) section.textContent = group;
    if (current.textContent !== name) current.textContent = name;
    const action = text(root.dataset.navigationOpen === 'true' ? 'Close navigation' : 'Open navigation');
    toggle.setAttribute('aria-label', compact ? action + ', ' + group + ', ' + name : action);
  }
  const titles = new MutationObserver(updateTitle);
  for (const page of pages) {
    titles.observe(page,{attributes:true,attributeFilter:['aria-pressed']});
    titles.observe(page.querySelector('.app-nav-label'),{subtree:true,characterData:true,childList:true});
  }
  titles.observe(shortcuts,{subtree:true,attributes:true,attributeFilter:['aria-current','hidden'],childList:true,characterData:true});
  function setOpen(open) {
    root.dataset.navigationOpen = String(open);
    toggle.setAttribute('aria-expanded', String(open));
    mark.dataset.state = open ? 'b' : 'a';
    panel.hidden = !open;
    updateTitle();
  }
  function close() { setOpen(false); }
  function configureNavigation(reset) {
    if (compact !== narrow.matches || !toggle.isConnected) {
      compact = narrow.matches;
      nav.classList.toggle('compact-navigation', compact);
      if (compact) {
        toggle.replaceChildren(mark, title);
        nav.append(toggle, panel);
        destinations.append(...pages);
      } else {
        if (panel.isConnected) {
          nav.append(...pages);
          panel.remove();
        }
        toggle.replaceChildren(menuIcon);
        header.querySelector('.brand').after(toggle);
      }
      toggle.setAttribute('aria-controls', compact ? panel.id : nav.id);
    }
    setOpen(!reset && root.dataset.navigationOpen === 'true');
  }
  // Keep the keyboard sequence in the same order as the visible header.
  const secondRow = matchMedia('(max-width: 1439px)');
  function placeNavigation() {
    const top = root.dataset.appNavigation === 'topbar';
    const parent = top ? header : placeholder.parentNode;
    const headerEnd = secondRow.matches && !narrow.matches ? null : header.querySelector('[data-hub-return]');
    const before = top ? headerEnd : placeholder.nextSibling;
    if (nav === before || (nav.parentNode === parent && nav.nextSibling === before)) return;
    const focused = nav.contains(document.activeElement) ? document.activeElement : null;
    parent.insertBefore(nav, before);
    focused?.focus({preventScroll:true});
  }
  secondRow.addEventListener('change', placeNavigation);
  narrow.addEventListener('change', () => {
    const active = document.activeElement;
    const inMenu = nav.contains(active) || active === toggle;
    apply(true);
    if (inMenu) {
      const selected = pages.find(button => button.getAttribute('aria-pressed') === 'true');
      (toggle.offsetWidth ? toggle : selected)?.focus({preventScroll:true});
    }
  });
  function apply(resized = false) {
    const override = identity?.managed ? identity.navigationOverride : local;
    // Keep the saved desktop choice, including an inherited dock, across rotation.
    const preferred = valid(override) ? override : identity?.appearance?.navigation;
    const value = narrow.matches || !valid(preferred) ? 'topbar' : preferred;
    const changed = resized || root.dataset.appNavigation !== value || !toggle.isConnected;
    if (changed) root.dataset.appNavigation = value;
    select.value = valid(override) ? override : 'follow-hub';
    select.disabled = saving;
    caption.textContent = text('Navigation layout');
    note.hidden = !narrow.matches;
    note.textContent = narrow.matches ? text('On phones, the menu stays in the header. This choice applies to larger screens.') : '';
    for (const option of select.options) option.textContent = text(option.dataset.label);
    // A background account refresh must not move focused controls or dismiss the menu.
    if (changed) placeNavigation();
    configureNavigation(changed);
  }
  toggle.onclick = () => {
    const open = root.dataset.navigationOpen !== 'true';
    setOpen(open);
    if (open && compact) panel.scrollTop = 0;
  };
  nav.addEventListener('click', event => {
    if (!event.target.closest('button[data-view],button[data-vpn-tab],#app-view-shortcuts button')) return;
    const restore = panel.contains(event.target) || panel.contains(document.activeElement);
    close();
    if (restore) toggle.focus({preventScroll:true});
  });
  document.addEventListener('keydown', event => {
    if (event.key === 'Escape' && root.dataset.navigationOpen === 'true') {
      close();
      toggle.focus({preventScroll:true});
    }
  });
  const closeOutside = event => {
    if (root.dataset.navigationOpen === 'true' && !nav.contains(event.target) && !toggle.contains(event.target)) close();
  };
  document.addEventListener('pointerdown', closeOutside);
  document.addEventListener('focusin', closeOutside);
  // Size sticky offsets to the selected language, font scale and actual dock.
  const geometry = new ResizeObserver(entries => {
    for (const {target} of entries) {
      const px = target.offsetHeight;
      if (px) root.style.setProperty(target === header ? '--measured-header' : '--measured-nav', px + 'px');
    }
  });
  geometry.observe(header);
  geometry.observe(nav);
  select.onchange = async () => {
    const navigationOverride = valid(select.value) ? select.value : null;
    saving = true; select.disabled = true;
    try {
      if (identity?.managed) {const saved = await api('auth/navigation',{navigationOverride},'PUT');identity={...identity,...saved};}
      else {local=navigationOverride; if(local)localStorage.setItem(key,local);else localStorage.removeItem(key);}
    } catch(error) {window.dispatchEvent(new CustomEvent('mediahub-theme-error',{detail:error.message}));}
    finally {saving=false;apply();}
  };
  window.addEventListener('mediahub-identity', event => {if(!saving){identity=event.detail;apply();}});
  new MutationObserver(() => apply()).observe(root,{attributes:true,attributeFilter:['lang']});
  const workspace=document.querySelector('#workspace');
  const visibility = () => {
    nav.hidden = toggle.hidden = workspace.hidden;
    if (workspace.hidden) close();
  };
  new MutationObserver(visibility).observe(workspace,{attributes:true,attributeFilter:['hidden']});
  apply(); visibility();
  // The slot stays available when the menu is detached for a desktop layout.
  globalThis.MediaSeedMenu = {shortcuts};
})();
