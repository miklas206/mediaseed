/* Pure result logic. A visual comparison never authorizes file reuse. */
globalThis.MediaSeedResults = (() => {
  const benefits = ['double', 'featured', 'internal', 'refundable'];
  const defaults = () => ({
    sort:'seeders', direction:'desc', minSeeders:1, availability:'all', auto:true,
    provider:'', free:'', double:false, featured:false, internal:false, refundable:false,
  });
  const perkFilter = f => !!f.free || benefits.some(field => f[field]);
  function includesPublic(f, scope) {
    return scope !== 'private' && !f.provider.startsWith('tracker:') && !perkFilter(f);
  }
  function includesTracker(f, scope, id) {
    return scope !== 'public' && (!f.provider || f.provider === 'tracker:' + id);
  }
  function discount(row, account, now = Date.now()) {
    if (!row.account) return {};
    const age = now / 1000 - account?.checkedAt;
    const valid = account?.id === row.account && account.status === 'ok' && age >= -5 && age <= 90;
    const events = valid && Array.isArray(account.globalEvents) ? account.globalEvents : null;
    const event = events?.find(e => e?.type === 'global_freeleech' && Date.parse(e.endsAt) > now);
    const fresh = Number.isFinite(row.checkedAt) && now / 1000 - row.checkedAt < 270 && now / 1000 >= row.checkedAt - 5;
    const local = fresh && [0,25,50,75,100].includes(row.freeleech) ? row.freeleech : null;
    const free = event ? 100 : local;
    const cost = Number.isSafeInteger(row.size) && row.size >= 0 && free !== null ? row.size * (100 - free) / 100 : null;
    const stats = valid && account.stats;
    const projected = cost !== null && Number.isFinite(stats?.uploaded) && stats.uploaded >= 0 &&
      Number.isFinite(stats.downloaded) && stats.downloaded >= 0 && stats.downloaded + cost > 0
      ? stats.uploaded / (stats.downloaded + cost) : null;
    return {free, local, cost, projected, endsAt:event?.endsAt, fresh, globalKnown:!!events};
  }
  function trackers(rows, filters, scope, accounts, now = Date.now()) {
    return rows.filter(r => includesTracker(filters, scope, r.account)).map(row => {
      const rate = discount(row, accounts.get(row.account), now);
      return {...row, rate};
    }).filter(row => {
      const count = row.seeders;
      if (filters.availability === 'dead') {
        if (count !== 0) return false;
      } else {
        const min = Math.max(filters.availability === 'alive' ? 1 : 0, filters.minSeeders);
        if (min && !(count >= min)) return false;
      }
      const free = row.rate.free;
      if (filters.free === 'unknown') { if (free !== null) return false; }
      else if (filters.free === 'partial') { if (!(free > 0 && free < 100)) return false; }
      else if (filters.free && free !== Number(filters.free)) return false;
      return benefits.every(key => !filters[key] || row.rate.fresh && row[key === 'double' ? 'double_upload' : key] === true);
    });
  }
  function order(rows, filters) {
    const {sort,direction} = filters;
    const value = row => {
      if (sort === 'freeleech') return row.rate?.free;
      if (sort === 'release_year') return Number(row.release_year) || null;
      if (sort === 'name' || sort === 'source') return row[sort]?.toLowerCase() || null;
      return row[sort];
    };
    return rows.slice().sort((a,b) => {
      const first = value(a), second = value(b);
      if (first == null || second == null) return Number(first == null) - Number(second == null);
      return (first < second ? -1 : first > second ? 1 : 0) * (direction === 'asc' ? 1 : -1);
    });
  }
  function nativeParams(f) {
    const trackerOrder = ['release_year','freeleech'].includes(f.sort);
    return {sort:trackerOrder ? 'seeders' : f.sort, direction:trackerOrder ? 'desc' : f.direction,
      minSeeders:f.availability === 'dead' ? 0 : Math.max(f.availability === 'alive' ? 1 : 0, f.minSeeders),
      ...(f.availability === 'dead' ? {zeroOnly:true} : {})};
  }
  function comparable(rows) {
    const candidates = new Map(), groups = new Map();
    for (const row of rows) {
      if (!Number.isSafeInteger(row.size) || row.size <= 0 || !row.name) continue;
      const title = row.name.normalize('NFKC').toLowerCase().replace(/[\s._-]+/g,' ').trim();
      if (!title) continue;
      const key = JSON.stringify([title,row.size]);
      if (!candidates.has(key)) candidates.set(key,[]);
      candidates.get(key).push(row);
    }
    for (const matches of candidates.values()) {
      if (new Set(matches.map(row => row.account ? 'tracker:' + row.account : 'plugin:' + row.source)).size < 2) continue;
      for (const row of matches) groups.set(row, matches);
    }
    return groups;
  }
  return {benefits, defaults, includesPublic, includesTracker, perkFilter, discount, trackers, order, nativeParams, comparable};
})();
