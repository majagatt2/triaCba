/*
 * Ventana emergente (23/12/2026): a[data-ventana] abre su pantalla encima de la lista. Al terminar se cierra y la lista
 * queda donde estaba: mismos filtros, misma pagina, misma altura y el renglon marcado un momento. Ver apps/registro/ventana.py.
 * Con data-lista, lo que se abre es una lista (ej. los precios, desde Configuracion): al guardar un renglon la ventana no se
 * cierra, vuelve a esa lista.
 */
(function () {
  'use strict';
  var CLAVE = 'triacba.posicion';
  try {
    if (window.frameElement && window.frameElement.id === 'ventana-marco') {      // esta pagina ya esta adentro de una
      document.documentElement.classList.add('en-ventana');
      window.parent.Ventana.conectar(document);
      return;
    }
  } catch (e) { return; }
  if (window.Ventana || !window.HTMLDialogElement) return;

  var dlg, marco, volver, titulo, enlace, pila, sucio, cambio;

  /* ---- la lista queda donde estaba ---- */
  function guardarPosicion(href) {
    var d = { p: location.pathname, y: window.scrollY, t: Date.now(), h: href || '' }, b = document.querySelector('.dataTable-input'),
        s = document.querySelector('.dataTable-selector'), a = document.querySelector('.dataTable-pagination li.active a');
    if (b) d.b = b.value;
    if (s) d.s = s.value;
    if (a) d.n = a.dataset.page;
    try { sessionStorage.setItem(CLAVE, JSON.stringify(d)); } catch (e) { /* sin memoria: vuelve arriba */ }
  }
  function reponerPosicion() {
    var d;
    try { d = JSON.parse(sessionStorage.getItem(CLAVE)); sessionStorage.removeItem(CLAVE); } catch (e) { return; }
    if (!d || d.p !== location.pathname || Date.now() - d.t > 60000) return;
    var s = document.querySelector('.dataTable-selector'), b = document.querySelector('.dataTable-input');
    if (s && d.s && s.value !== d.s) { s.value = d.s; s.dispatchEvent(new Event('change')); }
    if (b && d.b) { b.value = d.b; b.dispatchEvent(new Event('keyup')); }
    if (d.n) { var a = document.querySelector('.dataTable-pagination a[data-page="' + d.n + '"]'); if (a) a.click(); }
    var ir = function () { window.scrollTo(0, d.y); };
    ir(); window.addEventListener('load', ir);
    if (!d.h) return;
    document.querySelectorAll('a[data-ventana]').forEach(function (x) {
      if (x.href !== d.h) return;
      var fila = x.closest('tr, .ap-fila, .con-fila'); if (fila) fila.classList.add('recien');
    });
  }

  /* ---- la ventana ---- */
  function armar() {
    dlg = document.createElement('dialog');
    dlg.className = 'ventana';
    dlg.innerHTML = '<div class="ventana-cab"><button type="button" class="ventana-volver" hidden><span aria-hidden="true">‹</span> Volver</button>' +
      '<b></b><button type="button" class="ventana-cerrar">Cerrar <span aria-hidden="true">✕</span></button></div><div class="ventana-cuerpo"></div>';
    document.body.appendChild(dlg);
    volver = dlg.querySelector('.ventana-volver'); titulo = dlg.querySelector('b');
    dlg.querySelector('.ventana-cerrar').addEventListener('click', function () { cerrar(); });
    volver.addEventListener('click', function () {
      if (!puedeSalir()) return;
      pila.pop(); sucio = false; marco.contentWindow.location.replace(pila[pila.length - 1]);
    });
    dlg.addEventListener('cancel', function (e) { e.preventDefault(); cerrar(); });
    dlg.addEventListener('click', function (e) { if (e.target === dlg) cerrar(); });
  }
  function puedeSalir() { return !sucio || window.confirm('Escribiste algo que no se guardó. ¿Salir igual?'); }
  function cerrar(yaGuardo) {
    if (!dlg.open || (!yaGuardo && !puedeSalir())) return;
    var hubo = cambio, a = enlace;
    dlg.close(); marco.remove(); marco = null; document.documentElement.classList.remove('con-ventana');
    if (!hubo) return;
    if (a.closest('.pf-panel')) { document.dispatchEvent(new CustomEvent('ficha:actualizar')); return; }
    guardarPosicion(a.href); location.reload();
  }
  function abrir(a) {
    if (!dlg) armar();
    enlace = a; pila = []; sucio = cambio = false;
    titulo.textContent = a.dataset.ventana; volver.hidden = true;
    dlg.classList.toggle('angosta', a.hasAttribute('data-angosta'));
    marco = document.createElement('iframe');
    marco.id = 'ventana-marco'; marco.title = a.dataset.ventana || 'Detalle'; marco.src = a.href.split('#')[0];
    marco.addEventListener('load', alCargar);
    dlg.querySelector('.ventana-cuerpo').appendChild(marco);
    document.documentElement.classList.add('con-ventana');
    dlg.showModal();
  }
  function alCargar() {
    var doc, l;
    try { doc = marco.contentDocument; l = marco.contentWindow.location; } catch (e) { return; }
    if (!doc || l.href === 'about:blank') return;
    doc.documentElement.classList.add('en-ventana');
    conectar(doc);
  }
  /* Escucha lo que pasa adentro. La llama la pagina de adentro apenas esta lista, y si no (el Admin), al terminar de cargar. */
  function conectar(doc) {
    if (doc.ventanaLista) return;
    doc.ventanaLista = true; sucio = false;
    var l = doc.defaultView.location, i = pila.indexOf(l.href);
    if (i >= 0) pila.length = i + 1; else pila.push(l.href);
    var deLista = enlace.hasAttribute('data-lista');
    if (pila.length > 1 && !deLista) titulo.textContent = '';
    else titulo.textContent = enlace.dataset.ventana;
    volver.hidden = pila.length < 2;
    doc.addEventListener('click', function (e) {
      var a = e.target.closest && e.target.closest('a[href]');
      if (!a || e.defaultPrevented || e.ctrlKey || e.metaKey || e.shiftKey) return;
      if (a.hasAttribute('data-cerrar') || (a.target !== '_blank' && a.pathname === location.pathname && a.getAttribute('href')[0] !== '#')) {
        e.preventDefault(); cerrar();
      } else if (a.hasAttribute('data-ventana')) {
        e.preventDefault(); doc.defaultView.location.assign(a.href);
      }
    });
    doc.addEventListener('input', function (e) {
      if (e.target.closest('.actions, .action-select, #action-toggle')) return;      // elegir renglones en el Admin no es escribir
      if (e.isTrusted && e.target.form && e.target.form.method === 'post') sucio = true;
    });
    doc.addEventListener('submit', function (e) {
      var f = e.target;
      if (e.defaultPrevented || f.method !== 'post' || f.target) return;
      if (!deLista && !f.querySelector('[name=_ventana]')) {
        var o = doc.createElement('input'); o.type = 'hidden'; o.name = '_ventana'; o.value = '1'; f.appendChild(o);
      }
      cambio = true; sucio = false;
    });
    doc.addEventListener('keydown', function (e) {
      if (e.key === 'Escape' && !e.defaultPrevented && !doc.querySelector('dialog[open], .mfp-wrap')) cerrar();
    });
  }

  document.addEventListener('click', function (e) {
    var a = e.target.closest && e.target.closest('a[data-ventana]');
    if (!a || e.defaultPrevented || e.ctrlKey || e.metaKey || e.shiftKey || e.button) return;
    e.preventDefault(); abrir(a);
  });
  // los botones que se usan en la lista misma (Unir, Aplicar, Deshacer) tampoco la mandan arriba de todo
  document.addEventListener('submit', function (e) { if (!e.defaultPrevented && e.target.method === 'post') guardarPosicion(); });
  window.Ventana = { conectar: conectar, listo: function () { cambio = true; cerrar(true); } };
  reponerPosicion();
})();
