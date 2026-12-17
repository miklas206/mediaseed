/* Decorative packets represent measured throughput, never real network packets. */
globalThis.MediaSeedPackets = (() => {
  const sizes = ['small', 'medium', 'large'];
  const durations = [8.4, 5.6, 3.2];
  function count(rate) {
    return typeof rate === 'number' && Number.isFinite(rate) && rate > 0
      ? Math.min(32, Math.max(1, Math.ceil(2 * Math.log2(1 + rate / 16384)))) : 0;
  }
  // Lay out one pair of fibre bundles through the centres of the actual icons.
  // The download page and the VPN page show the same route in opposite directions.
  function tunnel(route, iconSelector) {
    const ns = 'http://www.w3.org/2000/svg';
    const drawing = document.createElementNS(ns, 'svg');
    drawing.setAttribute('class', 'route-tunnel');
    drawing.setAttribute('aria-hidden', 'true');
    drawing.setAttribute('focusable', 'false');
    const bundles = ['download', 'upload'].map(direction => {
      const group = document.createElementNS(ns, 'g');
      group.setAttribute('class', 'tunnel-' + direction);
      drawing.append(group);
      return ['glow','outer','inner','rail','signal'].map(name => {
        const path = document.createElementNS(ns, 'path');
        path.setAttribute('class', 'tunnel-' + name);
        path.setAttribute('pathLength', '100');
        group.append(path);
        return path;
      });
    });
    route.append(drawing);
    let lastSize = '';
    function resize() {
      const bounds = route.getBoundingClientRect();
      if (!bounds.width) return;
      const icons = Array.from(route.querySelectorAll(iconSelector), node => node.getBoundingClientRect());
      const x = icons.map(box => Math.round((box.left + box.width / 2 - bounds.left) * 10) / 10);
      const y = icons[0].top + icons[0].height / 2 - bounds.top;
      const size = [y,...x].join(',');
      if (size === lastSize) return;
      lastSize = size;
      drawing.style.left = x[0] + 'px';
      drawing.style.width = (x.at(-1) - x[0]) + 'px';
      drawing.style.top = y + 'px';
      for (const [direction, paths] of bundles.entries()) {
        // Each strand narrows under a node and fans out in the space between nodes.
        const side = direction === 0 ? -1 : 1;
        const tracks = [1, 1.65, .56, 1, 1].map(scale => {
          let path = 'M0 0';
          for (let i=1; i<x.length; ++i) {
            const span = x[i] - x[i-1];
            const half = span / 2;
            const rise = side * scale * Math.min(16, span * .135);
            const reach = half * (1.1 - scale*.34);
            path += 'c' + reach + ' 0 ' + (half * .62) + ' ' + rise + ' ' + half + ' ' + rise;
            path += 's' + (half - reach) + ' ' + (-rise) + ' ' + half + ' ' + (-rise);
          }
          return path;
        });
        paths.forEach((path, i) => path.setAttribute('d', tracks[i]));
        route.style.setProperty(direction ? '--upload-path' : '--download-path', 'path("' + tracks[3] + '")');
      }
    }
    const observer = new ResizeObserver(resize);
    observer.observe(route);
    route.querySelectorAll(iconSelector).forEach(icon => observer.observe(icon));
    if (typeof IntersectionObserver !== 'undefined') {
      new IntersectionObserver(([entry]) => {
        route.dataset.offscreen = String(!entry.isIntersecting);
      }).observe(route);
    }
    resize();
  }
  function mount(route) {
    const overlay = document.createElement('span');
    overlay.className = 'route-packets'; overlay.setAttribute('aria-hidden', 'true');
    const lanes = ['download', 'upload'].map(direction => {
      const lane = document.createElement('span');
      lane.className = 'packet-lane packet-lane-' + direction;
      overlay.append(lane); return {lane, target: 0, serial: 0};
    });
    route.append(overlay);
    if (route.querySelector('.route-vpn')) tunnel(route, '.route-icon');
    // Share the route animation clock: boarding happens at the measured VPN hop,
    // including reverse upload traffic. CSSOM keeps this compatible with the CSP.
    let boardingRules = null, boardingPosition = '';
    function placeBoarding(first, last, vpn) {
      if (!vpn || last.left <= first.left) return;
      const position = Math.max(5, Math.min(95, 100 *
        (vpn.left + vpn.width / 2 - first.left - first.width / 2 + 20) /
        (last.left + last.width / 2 - first.left - first.width / 2 + 40)));
      const key = position.toFixed(2);
      if (key === boardingPosition) return;
      if (!boardingRules) {
        const names = ['river-duck-board-down', 'river-duck-board-up', 'river-leaf-board-down', 'river-leaf-board-up'];
        const rules = [];
        for (const sheet of document.styleSheets) {
          try { rules.push(...sheet.cssRules); } catch { /* Cross-origin styles are unrelated. */ }
        }
        boardingRules = names.map(name => rules.find(rule => rule.name === name && rule.appendRule));
        if (boardingRules.some(rule => !rule)) { boardingRules = null; return; }
      }
      const before = (position - 2).toFixed(2), after = (position + 2).toFixed(2);
      const swim = 'transform:translateY(0) rotate(0deg)', ride = 'transform:translateY(-5px) rotate(0deg)', hop = 'transform:translateY(-12px) rotate(-8deg)';
      const frames = [
        [['0',swim],[before,swim],[key,hop],[after,ride],['100',ride]],
        [['0',ride],[before,ride],[key,hop],[after,swim],['100',swim]],
        [['0','opacity:0;transform:scale(.4)'],[before,'opacity:0;transform:scale(.4)'],[after,'opacity:1;transform:scale(1)'],['100','opacity:1;transform:scale(1)']],
        [['0','opacity:1;transform:scale(1)'],[before,'opacity:1;transform:scale(1)'],[after,'opacity:0;transform:scale(.4)'],['100','opacity:0;transform:scale(.4)']],
      ];
      boardingRules.forEach((rule, index) => {
        for (const frame of [...rule.cssRules]) rule.deleteRule(frame.keyText);
        for (const [offset, value] of frames[index]) rule.appendRule(offset + '%{' + value + '}');
      });
      boardingPosition = key;
    }
    function resize() {
      const icons = route.querySelectorAll('.route-icon');
      if (icons.length < 2) return;
      const bounds = route.getBoundingClientRect();
      const first = icons[0].getBoundingClientRect(), last = icons[icons.length - 1].getBoundingClientRect();
      if (!bounds.width || !first.width || !last.width) return;
      const start = first.left + first.width / 2 - bounds.left;
      const end = last.left + last.width / 2 - bounds.left;
      overlay.style.left = start + 'px'; overlay.style.width = (end - start) + 'px';
      overlay.style.top = (first.top + first.height / 2 - bounds.top) + 'px';
      overlay.style.setProperty('--packet-distance', (end - start + 20) + 'px');
      placeBoarding(first, last, route.querySelector('.route-vpn .route-icon')?.getBoundingClientRect());
    }
    if (typeof ResizeObserver !== 'undefined') new ResizeObserver(resize).observe(route);
    function updateLane(state, target, clear) {
      state.target = target;
      if (clear) {state.lane.replaceChildren(); return;}
      const reduced = document.documentElement.dataset.reducedMotion === 'true'
        || globalThis.matchMedia?.('(prefers-reduced-motion: reduce)').matches;
      if (reduced) while (state.lane.children.length > target) state.lane.lastElementChild.remove();
      while (state.lane.children.length < target) {
        const serial = state.serial++, size = serial % sizes.length;
        const packet = document.createElement('i'); packet.className = 'traffic-packet packet-' + sizes[size];
        packet.style.setProperty('--packet-duration', durations[size] + 's');
        const phase = (serial * .61803398875) % 1;
        packet.style.animationDelay = (-phase * durations[size]) + 's';
        packet.style.setProperty('--packet-rest', (phase * 100) + '%');
        packet.addEventListener('animationiteration', () => {
          if (state.lane.children.length > state.target) packet.remove();
        });
        state.lane.append(packet);
      }
    }
    return {update(down, up, verified) {
      const measured = verified && [down, up].every(value => typeof value === 'number' && Number.isFinite(value) && value >= 0);
      updateLane(lanes[0], measured ? count(down) : 0, !measured || down === 0);
      updateLane(lanes[1], measured ? count(up) : 0, !measured || up === 0);
      resize();
    }};
  }
  return {count, mount, tunnel};
})();
