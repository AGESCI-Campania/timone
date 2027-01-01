// Pagina di manutenzione: riprova ogni 10 secondi e appena si torna su Timone. Non basta la ricarica
// automatica del browser: nell'app installata su iPhone può restare ferma.
// Copia identica in deploy/nginx, per quando Django non risponde.
(() => {
  // Sempre una lettura, mai la ripetizione di un invio
  const riprova = () => { if (!document.hidden) location.replace(location.pathname + location.search); };
  document.addEventListener("visibilitychange", riprova);
  window.addEventListener("pageshow", (evento) => { if (evento.persisted) riprova(); });
  setInterval(riprova, 10_000);
})();
