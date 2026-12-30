{% load static %}// Service worker di Timone: serve solo per installare l'app e per le notifiche.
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

self.addEventListener("push", (evento) => {
  let dati = {};
  try { dati = evento.data.json(); } catch { /* messaggio vuoto: titolo generico */ }
  evento.waitUntil(self.registration.showNotification(dati.titolo || "Timone", {
    body: dati.testo || "",
    lang: "it",
    icon: "{% static 'timone/img/pwa/icona-192.png' %}",
    badge: "{% static 'timone/img/pwa/badge-notifiche-96.png' %}",
    data: { url: dati.url || "/" },
  }));
});

self.addEventListener("notificationclick", (evento) => {
  evento.notification.close();
  // Solo pagine di Timone
  const url = new URL(evento.notification.data?.url || "/", self.location.origin);
  const pagina = url.origin === self.location.origin ? url.href : self.location.origin;
  evento.waitUntil(self.clients.openWindow(pagina));
});
