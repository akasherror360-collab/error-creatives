/* Error Creatives — client photo selections (preview build).
   Demo only: state lives in this browser (localStorage). No client photos, no server. */
(function () {
  var KEY = 'ec.select.v1';

  /* Demo photos are the studio's own published portfolio images. */
  var PHOTOS = [];
  for (var i = 21; i <= 77; i++) PHOTOS.push('/i/f' + (i < 100 ? '0' + i : i) + '.jpg');

  var SEED = [
    {
      slug: 'lakshmi-catalogue', name: 'Sri Lakshmi Jewellery',
      event: 'Catalogue selection', detail: 'Nov 2026 · 24 photos',
      folder: 'Drive · Clients / Sri Lakshmi / Catalogue Nov',
      limit: 12, from: 0, count: 24, sent: false,
      liked: [2, 5, 9, 14, 19], skipped: [6, 11, 17]
    },
    {
      slug: 'rm-mahaveer', name: 'RM Mahaveer Jewellers',
      event: 'Antique earrings', detail: 'Dec 2026 · 18 photos',
      folder: 'Drive · Clients / RM Mahaveer / Antique',
      limit: 6, from: 24, count: 18, sent: false,
      liked: [], skipped: []
    },
    {
      slug: 'chettinad-textiles', name: 'Chettinad Textiles',
      event: 'Festive campaign', detail: 'Dec 2026 · 12 photos',
      folder: 'Drive · Clients / Chettinad / Festive',
      limit: 8, from: 42, count: 12, sent: true,
      liked: [0, 1, 3, 4, 6, 7, 9, 11], skipped: [2, 5, 8, 10]
    }
  ];

  function blank() {
    var st = { custom: [], picks: {} };
    SEED.forEach(function (c) {
      st.picks[c.slug] = { liked: c.liked.slice(), skipped: c.skipped.slice(), sent: c.sent };
    });
    return st;
  }

  function load() {
    var raw = null;
    try { raw = localStorage.getItem(KEY); } catch (e) { raw = null; }
    var st;
    try { st = raw ? JSON.parse(raw) : null; } catch (e) { st = null; }
    if (!st || !st.picks) st = blank();
    if (!st.custom) st.custom = [];
    SEED.forEach(function (c) { if (!st.picks[c.slug]) st.picks[c.slug] = { liked: [], skipped: [], sent: false }; });
    return st;
  }

  function save(st) {
    try { localStorage.setItem(KEY, JSON.stringify(st)); } catch (e) {}
  }

  function clients() {
    var st = load();
    return SEED.concat(st.custom);
  }

  function client(slug) {
    var all = clients();
    for (var i = 0; i < all.length; i++) if (all[i].slug === slug) return all[i];
    return null;
  }

  function picks(slug) {
    var st = load();
    return st.picks[slug] || { liked: [], skipped: [], sent: false };
  }

  function photoList(c) {
    var out = [];
    for (var i = 0; i < c.count; i++) out.push(PHOTOS[(c.from + i) % PHOTOS.length]);
    return out;
  }

  function setPick(slug, index, kind) {
    var st = load();
    var p = st.picks[slug] || (st.picks[slug] = { liked: [], skipped: [], sent: false });
    p.liked = p.liked.filter(function (n) { return n !== index; });
    p.skipped = p.skipped.filter(function (n) { return n !== index; });
    if (kind === 'like') p.liked.push(index);
    if (kind === 'skip') p.skipped.push(index);
    save(st);
    return p;
  }

  function setLimit(slug, limit) {
    var st = load();
    var found = null;
    st.custom.forEach(function (c) { if (c.slug === slug) found = c; });
    if (found) { found.limit = limit; save(st); return true; }
    SEED.forEach(function (c) { if (c.slug === slug) { c.limit = limit; st.limits = st.limits || {}; st.limits[slug] = limit; } });
    save(st);
    return true;
  }

  function limitOf(c) {
    var st = load();
    if (st.limits && st.limits[c.slug] != null) return st.limits[c.slug];
    return c.limit;
  }

  function markSent(slug, sent) {
    var st = load();
    var p = st.picks[slug] || (st.picks[slug] = { liked: [], skipped: [], sent: false });
    p.sent = !!sent;
    save(st);
  }

  function addClient(name, folder, limit, count) {
    var st = load();
    var slug = name.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '') || 'client';
    var base = slug, n = 2;
    while (client(slug) || st.custom.some(function (c) { return c.slug === slug; })) slug = base + '-' + (n++);
    var used = SEED.concat(st.custom).reduce(function (a, c) { return a + c.count; }, 0);
    st.custom.push({
      slug: slug, name: name, event: 'New selection', detail: 'New · ' + count + ' photos',
      folder: folder || 'Drive · folder not set', limit: limit, from: used % PHOTOS.length,
      count: count, sent: false
    });
    st.picks[slug] = { liked: [], skipped: [], sent: false };
    save(st);
    return slug;
  }

  function reset() {
    try { localStorage.removeItem(KEY); } catch (e) {}
  }

  window.SEL = {
    clients: clients, client: client, picks: picks, photoList: photoList,
    setPick: setPick, setLimit: setLimit, limitOf: limitOf, markSent: markSent,
    addClient: addClient, reset: reset, count: PHOTOS.length
  };
})();
