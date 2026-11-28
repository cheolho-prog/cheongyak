// ?쒕퉬?ㅼ썙而? ?ㅽ봽?쇱씤 罹먯떆? ?몄떆 ?뚮┝ 泥섎━
const CACHE = "cheongyak-v5";
const SHELL = ["./", "index.html", "style.css", "app.js", "config.js", "rules.json", "manifest.webmanifest", "icons/icon-192.png"];

self.addEventListener("install", (e) => {
  e.waitUntil(caches.open(CACHE).then((c) => c.addAll(SHELL)).then(() => self.skipWaiting()));
});
self.addEventListener("activate", (e) => {
  e.waitUntil(caches.keys().then((keys) => Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k))))
    .then(() => self.clients.claim()));
});
// ?ㅽ듃?뚰겕 ?곗꽑, ?ㅽ뙣?섎㈃ 罹먯떆 (怨듦퀬 ?곗씠?곌? ??理쒖떊?대룄濡?
self.addEventListener("fetch", (e) => {
  if (e.request.method !== "GET" || new URL(e.request.url).origin !== location.origin) return;
  e.respondWith(
    fetch(e.request).then((res) => {
      const copy = res.clone();
      caches.open(CACHE).then((c) => c.put(e.request, copy));
      return res;
    }).catch(() => caches.match(e.request, { ignoreSearch: true }))
  );
});

self.addEventListener("push", (e) => {
  let data = {};
  try { data = e.data ? e.data.json() : {}; } catch { data = { body: e.data && e.data.text() }; }
  e.waitUntil(self.registration.showNotification(data.title || "泥?빟 ?뚮━誘?, {
    body: data.body || "???뚯떇???덉뒿?덈떎.",
    icon: "icons/icon-192.png",
    badge: "icons/icon-192.png",
    tag: data.tag,
    data: { url: data.url || "./" },
  }));
});

self.addEventListener("notificationclick", (e) => {
  e.notification.close();
  const url = new URL(e.notification.data?.url || "./", self.registration.scope).href;
  e.waitUntil(clients.matchAll({ type: "window", includeUncontrolled: true }).then((list) => {
    for (const c of list) if (c.url.startsWith(self.registration.scope)) { c.navigate(url); return c.focus(); }
    return clients.openWindow(url);
  }));
});
