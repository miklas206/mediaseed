/* Shared by the main workspace and the browser-extension guide. */
(() => {
  const back = document.querySelector('[data-hub-return]');
  function updateReturn(identity) {
    back.hidden = true;
    back.removeAttribute('href');
    if (!identity?.managed || !identity.hubHomeUrl) return;
    let url;
    try {
      url = new URL(identity.hubHomeUrl);
    } catch {
      return;
    }
    if (url.protocol !== 'https:' || url.username || url.password ||
        url.pathname !== '/' || url.search || url.hash) return;
    back.href = url.href;
    back.hidden = false;
  }

  window.addEventListener('mediahub-identity', event => updateReturn(event.detail));
  updateReturn(globalThis.MediaAppIdentity);

  const version = document.querySelector('.footer-version');
  fetch('/healthz', {cache: 'no-store'})
    .then(response => response.ok ? response.json() : null)
    .then(health => {
      if (typeof health?.version !== 'string') return;
      if (version) version.textContent = health.version;
      const login = document.querySelector('.login-version');
      if (login) login.textContent = health.version;
    })
    .catch(() => {});
})();
