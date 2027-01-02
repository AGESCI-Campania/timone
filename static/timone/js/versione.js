// Pagina rimasta aperta dopo un aggiornamento di Timone (D-80): si ricarica da sola oppure, se c'è
// qualcosa di scritto e non inviato, compare l'avviso con «Aggiorna».
(() => {
  const avviso = document.getElementById("versione-nuova");
  if (!avviso) return;
  const { versione, url } = avviso.dataset;
  // Ricaricare il risultato di un invio lo ripeterebbe: lì decide la persona
  const daInvio = "daInvio" in avviso.dataset;
  const OGNI_MS = 15 * 60_000;
  const PAUSA_MS = 30_000;
  let ultimo = -Infinity;
  let inviato = false;

  document.addEventListener("submit", () => { inviato = true; });

  function cambiato(campo) {
    if (campo.type === "hidden") return false;
    if (campo.type === "file") return campo.files.length > 0;
    if (campo.type === "checkbox" || campo.type === "radio") return campo.checked !== campo.defaultChecked;
    if (campo.tagName !== "SELECT") return campo.value !== campo.defaultValue;
    const opzioni = [...campo.options];
    // Senza una scelta nella pagina, in un menù a tendina il browser prende la prima
    if (!campo.multiple && !opzioni.some((o) => o.defaultSelected)) return campo.selectedIndex > 0;
    return opzioni.some((o) => o.selected !== o.defaultSelected);
  }

  const inUso = () => daInvio || inviato || document.querySelector(".htmx-request")
    || [...document.querySelectorAll("input, textarea, select")].some(cambiato);

  // Sempre una lettura, mai la ripetizione di un invio
  const ricarica = () => (daInvio ? location.replace(location.pathname + location.search) : location.reload());

  async function controlla() {
    if (document.hidden || !avviso.hidden || performance.now() - ultimo < PAUSA_MS) return;
    ultimo = performance.now();
    let attuale;
    try {
      const risposta = await fetch(url, { cache: "no-store" });
      if (!risposta.ok) return; // manutenzione o accesso scaduto
      attuale = (await risposta.json()).versione;
    } catch {
      return; // senza rete
    }
    if (!attuale) return;
    const server = document.getElementById("versione-server"); // nel piè di pagina
    if (server) server.textContent = `Server v${attuale}`;
    if (attuale === versione) return;
    // Il segno sta nella cronologia della scheda, non sul dispositivo: un solo tentativo per versione
    if (inUso() || history.state?.timoneRicaricata === attuale) {
      avviso.hidden = false;
      return;
    }
    history.replaceState({ ...history.state, timoneRicaricata: attuale }, "");
    ricarica();
  }

  avviso.querySelector("button").addEventListener("click", ricarica);
  document.addEventListener("visibilitychange", controlla);
  window.addEventListener("pageshow", (evento) => {
    if (!evento.persisted) return;
    inviato = false;
    controlla();
  });
  setInterval(controlla, OGNI_MS);
})();
