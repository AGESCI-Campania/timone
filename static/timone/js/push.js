// Profilo: attiva le notifiche push su questo dispositivo
(() => {
  const area = document.getElementById("push");
  if (!area || !("serviceWorker" in navigator) || !("PushManager" in window)) return;
  const pulsante = area.querySelector("button");
  const stato = area.querySelector("[role=status]");
  const gettone = area.querySelector("[name=csrfmiddlewaretoken]").value;

  function chiave(testo) {
    const base64 = testo.replace(/-/g, "+").replace(/_/g, "/").padEnd(Math.ceil(testo.length / 4) * 4, "=");
    return Uint8Array.from(atob(base64), (c) => c.charCodeAt(0));
  }

  async function attiva() {
    if (await Notification.requestPermission() !== "granted") {
      stato.textContent = "Le notifiche sono bloccate: consentile dalle impostazioni del browser.";
      return;
    }
    pulsante.disabled = true;
    try {
      const registrazione = await navigator.serviceWorker.ready;
      // Un'iscrizione fatta con una chiave vecchia non riceve più niente
      await (await registrazione.pushManager.getSubscription())?.unsubscribe();
      const iscrizione = await registrazione.pushManager.subscribe({
        userVisibleOnly: true,
        applicationServerKey: chiave(area.dataset.chiave),
      });
      const risposta = await fetch(area.dataset.url, {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-CSRFToken": gettone },
        body: JSON.stringify(iscrizione),
      });
      if (!risposta.ok) throw new Error(risposta.status);
      location.reload();
    } catch {
      stato.textContent = "Non è stato possibile attivare le notifiche. Riprova.";
      pulsante.disabled = false;
    }
  }

  stato.textContent = "";
  pulsante.hidden = false;
  pulsante.addEventListener("click", attiva);
})();
