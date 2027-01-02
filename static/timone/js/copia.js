// Pulsanti «Copia»: data-copia è l'id dell'elemento da copiare. L'esito va nello <span role="status">
// accanto, che lo mostra e lo fa leggere allo screen reader.
(() => {
  const timer = new WeakMap();

  document.addEventListener("click", async (evento) => {
    const pulsante = evento.target.closest("button[data-copia]");
    if (!pulsante) return;
    const esito = pulsante.nextElementSibling;
    let messaggio = "Copiato";
    try {
      await navigator.clipboard.writeText(document.getElementById(pulsante.dataset.copia).textContent);
    } catch {
      messaggio = "Copia non riuscita: seleziona il testo a mano.";
    }
    clearTimeout(timer.get(pulsante));
    esito.textContent = "";
    requestAnimationFrame(() => { esito.textContent = messaggio; });
    timer.set(pulsante, setTimeout(() => { esito.textContent = ""; }, 4000));
  });
})();
