/*
 * En el celular y en la app instalada, las fotos y PDF (/media/...) se abren en una ventana con boton de cerrar.
 * Antes se abrian "en otra pestaña": en la app instalada eso ocupa toda la pantalla y no hay como volver.
 * En la computadora siguen abriendose en otra pestaña.
 */
(function () {
  'use strict';
  var dlg, cuerpo, bajar;
  function enApp() {
    return window.navigator.standalone === true || window.matchMedia('(display-mode: standalone)').matches ||
      window.matchMedia('(max-width: 900px)').matches;
  }
  function armar() {
    dlg = document.createElement('dialog');
    dlg.className = 'visor-app';
    dlg.innerHTML = '<div class="visor-app-cab"><a download>Descargar</a><button type="button" aria-label="Cerrar">✕ Cerrar</button></div><div class="visor-app-cuerpo"></div>';
    var css = document.createElement('style');
    css.textContent = '.visor-app{border:0;padding:0;margin:0;width:100vw;max-width:100vw;height:100vh;height:100dvh;max-height:100dvh;background:#0E1A26;color:#fff}' +
      '.visor-app[open]{display:flex;flex-direction:column}' +
      '.visor-app-cab{display:flex;justify-content:space-between;align-items:center;gap:12px;padding:calc(10px + env(safe-area-inset-top)) 14px 10px;background:#0E2A47}' +
      '.visor-app-cab a{color:#fff;font-size:.95rem}' +
      '.visor-app-cab button{border:0;border-radius:8px;background:#fff;color:#0E2A47;font-weight:700;font-size:1.05rem;padding:10px 16px}' +
      '.visor-app-cuerpo{flex:1;min-height:0;overflow:auto;display:flex}' +
      '.visor-app-cuerpo img{max-width:100%;max-height:100%;margin:auto;object-fit:contain}' +
      '.visor-app-cuerpo img.grande{max-width:none;max-height:none;width:220%;margin:0}' +
      '.visor-app-cuerpo iframe{flex:1;border:0;background:#fff}';
    document.head.appendChild(css);
    document.body.appendChild(dlg);
    cuerpo = dlg.querySelector('.visor-app-cuerpo'); bajar = dlg.querySelector('a');
    dlg.querySelector('button').addEventListener('click', function () { dlg.close(); });
    dlg.addEventListener('close', function () {
      cuerpo.innerHTML = '';
      if (history.state && history.state.visor) history.back();
    });
    window.addEventListener('popstate', function () { if (dlg.open) dlg.close(); });     // boton "atras" del telefono
  }
  document.addEventListener('click', function (e) {
    var a = e.target.closest && e.target.closest('a[target="_blank"]');
    if (!a || a.origin !== location.origin || a.pathname.indexOf('/media/') !== 0 || !enApp() || !window.HTMLDialogElement) return;
    e.preventDefault();
    if (!dlg) armar();
    var esPdf = /\.pdf$/i.test(a.pathname), v = document.createElement(esPdf ? 'iframe' : 'img');
    v.src = a.href;
    if (!esPdf) { v.alt = a.textContent.trim(); v.addEventListener('click', function () { v.classList.toggle('grande'); }); }
    cuerpo.appendChild(v); bajar.href = a.href;
    history.pushState({ visor: true }, '');
    dlg.showModal();
  });
})();
