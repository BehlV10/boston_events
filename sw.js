// Keeps My Schedule on the phone, so saved events open without a signal. The events themselves are in this
// browser's localStorage; this file only stores the page that shows them. Everything else goes to the network
// as if this file weren't here.
var CACHE = 'my-schedule-1', PAGE = new URL('schedule/', self.registration.scope).href;

self.addEventListener('install', function (e) {
  self.skipWaiting();
  e.waitUntil(caches.open(CACHE).then(function (c) { return c.add(new Request(PAGE, { cache: 'reload' })); }));
});
self.addEventListener('activate', function (e) {
  e.waitUntil(caches.keys().then(function (ks) {
    return Promise.all(ks.filter(function (k) { return k.indexOf('my-schedule-') === 0 && k !== CACHE; }).map(function (k) { return caches.delete(k); }));
  }));
});
self.addEventListener('fetch', function (e) {
  if (e.request.mode !== 'navigate' || e.request.method !== 'GET') return;
  var mine = e.request.url.split('#')[0].split('?')[0] === PAGE;
  e.respondWith(fetch(e.request).then(function (r) {
    if (mine && r.ok) { var copy = r.clone(); e.waitUntil(caches.open(CACHE).then(function (c) { return c.put(PAGE, copy); })); }
    return r;
  }).catch(function () {
    return caches.match(PAGE).then(function (r) { return r || Response.error(); });   // any page, offline: what you saved
  }));
});
