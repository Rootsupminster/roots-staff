// Roots Manager: phone alerts (stay-later requests). No page caching here – the page always loads fresh.
// v3: other pages open directly. v2: tapping an alert also leaves a note the page picks up when it comes to the front (iPhone doesn't always
// pass the link through when it reopens the app).
self.addEventListener('install', () => self.skipWaiting());
self.addEventListener('activate', e => e.waitUntil(self.clients.claim()));

self.addEventListener('push', e => {
  let d = {};
  try { d = e.data ? e.data.json() : {}; } catch (_) { d = { title: 'Roots', body: e.data ? e.data.text() : '' }; }
  e.waitUntil(self.registration.showNotification(d.title || 'Roots', {
    body: d.body || '',
    tag: d.tag || 'roots',
    renotify: true,
    icon: '../icon-192.png',
    badge: '../icon-192.png',
    data: { url: d.url || './' }
  }));
});

self.addEventListener('notificationclick', e => {
  e.notification.close();
  const url = new URL((e.notification.data && e.notification.data.url) || './', self.registration.scope).href;
  e.waitUntil((async () => {
    try {
      const c = await caches.open('roots-alert-click');
      await c.put('last', new Response(JSON.stringify({ url, at: Date.now() }), { headers: { 'Content-Type': 'application/json' } }));
    } catch (_) {}
    // Links to other pages (e.g. Checks) just open that page
    if (!url.startsWith(self.registration.scope)) { try { await self.clients.openWindow(url); } catch (_) {} return; }
    const list = await self.clients.matchAll({ type: 'window', includeUncontrolled: true });
    const mine = list.filter(c => c.url.startsWith(self.registration.scope));
    if (mine.length) {
      mine.forEach(c => { try { c.postMessage({ type: 'roots-open', url }); } catch (_) {} });
      try { await mine[0].focus(); return; } catch (_) {}
    }
    try { await self.clients.openWindow(url); } catch (_) {}
  })());
});
