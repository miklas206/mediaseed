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
  const landscapeRow = matchMedia('(min-width: 700px) and (max-width: 1039px) and (max-height: 500px)');
  const pages = Array.from(nav.querySelectorAll('button[data-view]'));
  const secondary = pages.filter(button => !['downloads','torrent-search','feeds','vpn'].includes(button.dataset.view));
  const panel = document.createElement('div');
  panel.id = 'app-more-panel';
  const shortSearch = document.createElement('span');
  shortSearch.className = 'app-short-label';
  shortSearch.setAttribute('aria-hidden', 'true');
  nav.querySelector('[data-view="torrent-search"]')?.append(shortSearch);
  const mark = document.createElement('span');
  mark.className = 't-icon-swap';
  for (const [key, path] of [['a','<path d="M4 12h.2M12 12h.2M20 12h.2" stroke-width="4"/>'], ['b','<path d="m6 6 12 12M6 18 18 6"/>']]) {
    const glyph = icon(path);
    glyph.classList.add('t-icon');
    glyph.dataset.icon = key;
    mark.append(glyph);
  }
  const moreLabel = document.createElement('span');
  const menuIcon = icon('<path d="M4 6h16M4 12h16M4 18h16"/>');
  let compact = false;
  const control = document.createElement('label'); control.className = 'app-navigation-setting';
  const caption = document.createElement('span'), select = document.createElement('select');
  const choices = [['follow-hub','Follow MediaHub'],['sidebar','Sidebar'],['topbar','Top navigation'],['dock-top','Top dock'],['dock-bottom','Bottom dock'],['launcher','Compact menu']];
  for (const [value,label] of choices) {const option = new Option(label,value);option.dataset.label=label;select.append(option);}
  control.append(caption,select); settings.querySelector('.app-settings-panel').append(control);
  const key = nav.querySelector('[data-view]') ? 'mediaseed.navigation.v1' : 'mediavpn.navigation.v1';
  let identity = globalThis.MediaAppIdentity || null, local = null, saving = false;
  try {local = localStorage.getItem(key);} catch {}
  const valid = value => choices.some(([id]) => id === value && id !== 'follow-hub');
  const text = value => globalThis.MediaAppI18n?.t(value) || value;
  function setOpen(open) {
    root.dataset.navigationOpen = String(open);
    toggle.setAttribute('aria-expanded', String(open));
    mark.dataset.state = open ? 'b' : 'a';
    panel.hidden = !open;
    moreLabel.textContent = text(open ? 'Close' : 'More');
    toggle.setAttribute('aria-label', text(open ? 'Close navigation' : compact ? 'More' : 'Open navigation'));
  }
  function close() { setOpen(false); }
  function configureNavigation(reset) {
    // Use the actual view buttons so permissions, alerts and history have one owner.
    const next = pages.length > 0 && narrow.matches && ['topbar','dock-top','dock-bottom'].includes(root.dataset.appNavigation);
    if (compact !== next || !toggle.isConnected) {
      compact = next;
      nav.classList.toggle('compact-navigation', compact);
      if (compact) {
        toggle.replaceChildren(mark, moreLabel);
        nav.append(toggle, panel);
        panel.append(...secondary);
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
    shortSearch.textContent = text('Search');
    setOpen(!reset && root.dataset.navigationOpen === 'true');
  }
  narrow.addEventListener('change', () => configureNavigation(true));
  // Keep the keyboard sequence in the same order as the visible header.
  const secondRow = matchMedia('(max-width: 1439px)');
  function placeNavigation() {
    const top = root.dataset.appNavigation === 'topbar';
    const parent = top ? header : placeholder.parentNode;
    const before = top ? (secondRow.matches && !landscapeRow.matches ? null : header.querySelector('[data-hub-return]')) : placeholder.nextSibling;
    if (nav === before || (nav.parentNode === parent && nav.nextSibling === before)) return;
    const focused = nav.contains(document.activeElement) ? document.activeElement : null;
    parent.insertBefore(nav, before);
    focused?.focus({preventScroll:true});
  }
  secondRow.addEventListener('change', placeNavigation);
  landscapeRow.addEventListener('change', placeNavigation);
  function apply() {
    const override = identity?.managed ? identity.navigationOverride : local;
    const value = valid(override) ? override : valid(identity?.appearance?.navigation) ? identity.appearance.navigation : 'topbar';
    const changed = root.dataset.appNavigation !== value || !toggle.isConnected;
    if (changed) root.dataset.appNavigation = value;
    select.value = valid(override) ? override : 'follow-hub';
    select.disabled = saving;
    caption.textContent = text('Navigation layout');
    for (const option of select.options) option.textContent = text(option.dataset.label);
    // A background account refresh must not move focused controls or dismiss the menu.
    if (changed) placeNavigation();
    configureNavigation(changed);
  }
  toggle.onclick = () => setOpen(root.dataset.navigationOpen !== 'true');
  nav.addEventListener('click', event => {
    if (!event.target.closest('button[data-view],button[data-vpn-tab]')) return;
    const restore = panel.contains(document.activeElement);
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
  new MutationObserver(apply).observe(root,{attributes:true,attributeFilter:['lang']});
  const workspace=document.querySelector('#workspace');
  const visibility=()=>{nav.hidden=workspace.hidden;toggle.hidden=workspace.hidden;};
  new MutationObserver(visibility).observe(workspace,{attributes:true,attributeFilter:['hidden']});
  apply(); visibility();
})();
