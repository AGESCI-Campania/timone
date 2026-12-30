// Service worker di Timone: serve per installare l'app e, più avanti, per le notifiche.
// Timone funziona solo online: in cache c'è solo la pagina che avvisa quando manca la rete.
const CACHE = "timone-senza-rete-v1";
const PAGINA = "{% url 'senza_rete' %}";

self.addEventListener("install", (evento) => {
  evento.waitUntil(caches.open(CACHE).then((cache) => cache.add(PAGINA)).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (evento) => {
  evento.waitUntil(
    caches.keys()
      .then((nomi) => Promise.all(nomi.filter((n) => n !== CACHE).map((n) => caches.delete(n))))
      .then(() => self.clients.claim()),
  );
});

self.addEventListener("fetch", (evento) => {
  if (evento.request.mode !== "navigate") return;
  evento.respondWith(fetch(evento.request).catch(() => caches.match(PAGINA)));
});
