// Aggiornamenti: ogni 5 secondi rilegge la pagina e ne sostituisce solo l'avanzamento. Mentre
// Timone si riavvia le richieste falliscono: la pagina resta qui e riprova.
(() => {
  const avviso = document.getElementById("riavvio");
  if (!document.querySelector("#avanzamento[data-in-corso]")) return;

  async function controlla() {
    try {
      const risposta = await fetch(location.pathname, { cache: "no-store" });
      if (!risposta.ok) throw new Error(risposta.status);
      const pagina = new DOMParser().parseFromString(await risposta.text(), "text/html");
      const nuovo = pagina.getElementById("avanzamento");
      if (!nuovo || !nuovo.hasAttribute("data-in-corso")) return location.reload();
      avviso.hidden = true;
      document.getElementById("avanzamento").replaceWith(nuovo);
    } catch {
      avviso.hidden = false;
    }
    setTimeout(controlla, 5000);
  }
  setTimeout(controlla, 5000);
})();
