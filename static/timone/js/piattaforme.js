// Stato delle piattaforme: dopo «Controlla ora» rilegge la pagina finché il server non ha risposto, e
// sostituisce solo il quadro. Quanto aspettare lo decide la pagina: qui c'è solo un limite di sicurezza.
(() => {
  const stato = document.getElementById("lettura");
  const quadro = () => document.getElementById("quadro");
  if (!quadro()?.hasAttribute("data-in-attesa")) return;
  const OGNI_MS = 3000;
  let restano = 60;

  async function controlla() {
    try {
      const risposta = await fetch(location.pathname, { cache: "no-store" });
      const pagina = new DOMParser().parseFromString(await risposta.text(), "text/html");
      const nuovo = risposta.ok && pagina.getElementById("quadro");
      if (nuovo && !nuovo.hasAttribute("data-in-attesa")) {
        quadro().replaceWith(nuovo);
        stato.textContent = nuovo.querySelector("[data-scaduta]") ? "Il server non ha risposto." : "Dati aggiornati.";
        return;
      }
    } catch { /* senza rete si riprova */ }
    restano -= 1;
    if (restano > 0) setTimeout(controlla, OGNI_MS);
    else stato.textContent = "Il server non ha ancora risposto: ricarica la pagina fra poco.";
  }
  setTimeout(controlla, OGNI_MS);
})();
