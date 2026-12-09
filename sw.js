// Service worker : l'app s'ouvre même sans réseau (dernières données connues).
const VERSION = "bot-bourse-v18";
const COQUILLE = ["./", "./index.html", "./manifest.webmanifest", "./apple-touch-icon.png", "./icon-192.png"];

self.addEventListener("install", e => {
  e.waitUntil(caches.open(VERSION).then(c => c.addAll(COQUILLE)).then(() => self.skipWaiting()));
});
self.addEventListener("activate", e => {
  e.waitUntil(caches.keys().then(ks => Promise.all(ks.filter(k => k !== VERSION).map(k => caches.delete(k))))
    .then(() => self.clients.claim()));
});
self.addEventListener("fetch", e => {
  const url = new URL(e.request.url);
  if (e.request.method !== "GET" || url.origin !== location.origin) return;
  // données et page : réseau d'abord (toujours le plus frais), cache si hors ligne
  e.respondWith(
    fetch(e.request).then(r => {
      if (r.ok) { const copie = r.clone(); caches.open(VERSION).then(c => c.put(url.pathname.endsWith("data.json") ? "./data.json" : e.request, copie)); }
      return r;
    }).catch(() => caches.match(url.pathname.endsWith("data.json") ? "./data.json" : e.request))
  );
});
