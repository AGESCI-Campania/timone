// Menù compresso: si vedono solo le icone. Premendo quella di un gruppo il menù si allarga e lo apre.
(() => {
  const barra = document.getElementById("agSidebar");
  const pulsante = document.getElementById("agSidebarToggle");
  if (!barra || !pulsante) return;
  const largo = window.matchMedia("(min-width: 1024px)");

  barra.addEventListener("click", (evento) => {
    const titolo = evento.target.closest("summary");
    if (!titolo || !largo.matches || !barra.classList.contains("ag-sidebar--collapsed")) return;
    evento.preventDefault();
    pulsante.click();
    titolo.parentElement.open = true;
  });
})();
