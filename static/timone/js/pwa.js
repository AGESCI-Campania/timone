// Registra il service worker
if ("serviceWorker" in navigator) {
  navigator.serviceWorker.register("/sw.js").catch(() => {});
}

// Suggerisce di installare l'app (templates/core/_installa_app.html)
(() => {
  const area = document.getElementById("installa-app");
  if (!area || navigator.standalone || window.matchMedia("(display-mode: standalone)").matches) return;

  function mostra(parte) {
    area.querySelector(`[data-installa="${parte}"]`).hidden = false;
    area.hidden = false;
  }

  // Safari non ha una richiesta di installazione: si possono solo spiegare i passaggi.
  // L'iPad si presenta come un Mac, ma ha lo schermo a più tocchi.
  const ios = /iPhone|iPad|iPod/.test(navigator.userAgent)
    || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
  if (ios) {
    mostra("ios");
    return;
  }

  // Questo evento arriva solo se il browser può installare Timone e non l'ha già fatto
  let richiesta = null;
  window.addEventListener("beforeinstallprompt", (evento) => {
    evento.preventDefault();
    richiesta = evento;
    mostra("pulsante");
  });
  window.addEventListener("appinstalled", () => { area.hidden = true; });
  area.querySelector('[data-installa="pulsante"] button').addEventListener("click", async () => {
    if (!richiesta) return;
    const aperta = richiesta;
    richiesta = null; // ogni richiesta si può usare una volta sola
    await aperta.prompt();
    await aperta.userChoice;
    area.hidden = true;
  });
})();
