/*
 * Ficha de la persona al costado (22/12/2026). Tocar un nombre (a[data-ficha]) la abre sin salir de la lista.
 * En pantallas chicas, o con Ctrl / boton del medio, el link abre la pagina completa como cualquier otro.
 */
(function () {
  'use strict';
  var panel, cuerpo, origen, pedido = 0, cambio = false;
  function cerrar() {
    if (!panel || panel.hidden) return;
    panel.hidden = true; cuerpo.innerHTML = ''; pedido++;
    if (origen) { origen.classList.remove('abierta'); origen.focus({ preventScroll: true }); }
    if (cambio) location.reload();                       // se corrigio algo desde la ficha: la lista de atras quedo vieja
  }
  function armar() {
    panel = document.createElement('aside');
    panel.className = 'pf-panel'; panel.setAttribute('aria-label', 'Ficha de la persona'); panel.tabIndex = -1; panel.hidden = true;
    panel.innerHTML = '<div class="pf-barra"><a target="_blank" rel="noopener">Abrir en otra pestaña</a><button type="button">Cerrar <span aria-hidden="true">✕</span></button></div><div class="pf-cuerpo"></div>';
    document.body.appendChild(panel);
    cuerpo = panel.querySelector('.pf-cuerpo');
    panel.querySelector('button').addEventListener('click', cerrar);
    document.addEventListener('keydown', function (e) { if (e.key === 'Escape' && !document.querySelector('dialog[open]')) cerrar(); });
  }
  function cargar(url, opciones) {
    var n = ++pedido;
    fetch(url, Object.assign({ credentials: 'same-origin' }, opciones)).then(function (r) {
      if (!r.ok) throw r.status;
      return r.text();
    }).then(function (html) {
      if (n !== pedido) return;
      if (html.indexOf('class="pf"') < 0) { location.reload(); return; }          // se vencio la sesion
      cuerpo.innerHTML = html; cuerpo.scrollTop = 0;
    }).catch(function () {
      if (n === pedido) cuerpo.innerHTML = '<p class="pf-gris p-3">No se pudo abrir la ficha. Probá de nuevo.</p>';
    });
  }
  document.addEventListener('click', function (e) {
    var a = e.target.closest && e.target.closest('a[data-ficha]');
    if (!a || e.ctrlKey || e.metaKey || e.shiftKey || e.button || window.innerWidth < 900 || !window.fetch) return;
    e.preventDefault();
    if (!panel) armar();
    if (origen) origen.classList.remove('abierta');
    origen = a; a.classList.add('abierta');
    panel.querySelector('.pf-barra a').href = a.href;
    cuerpo.innerHTML = '<p class="pf-gris p-3">Abriendo…</p>'; panel.hidden = false; panel.focus({ preventScroll: true });
    cargar(a.href + '?panel=1');
  });
  // se guardo algo en una ventana abierta desde la ficha (ventana.js)
  document.addEventListener('ficha:actualizar', function () { cambio = true; cargar(origen.href + '?panel=1'); });
  document.addEventListener('submit', function (e) {
    var f = e.target;
    if (e.defaultPrevented || !panel || !panel.contains(f) || !f.hasAttribute('data-ficha-form')) return;
    e.preventDefault();
    cargar(f.action, { method: 'POST', body: new FormData(f) });
  });
})();
