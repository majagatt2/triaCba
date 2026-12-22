/*
 * Lector de QR con la camara del celular (mesa de acreditacion).
 *   abrirEscaner({titulo, ayuda, alLeer})
 * alLeer(texto) devuelve (o promete) '' si ya esta (se cierra) o el mensaje a mostrar (sigue leyendo).
 * Usa el lector del navegador si existe (Android) y si no jsQR (iPhone), que se baja solo la primera vez.
 */
(function () {
  'use strict';
  var base = document.currentScript.src.replace(/escaner\.js.*$/, '');
  var dlg, video, aviso, flujo = null, activo = false, detector = null, lienzo = document.createElement('canvas');

  function armar() {
    dlg = document.createElement('dialog');
    dlg.className = 'esc';
    dlg.innerHTML = '<div class="esc-cab"><b></b><button type="button" class="esc-x" aria-label="Cerrar">✕</button></div>' +
      '<div class="esc-video"><video playsinline muted></video><span class="esc-marco"></span></div>' +
      '<p class="esc-aviso" role="status"></p>';
    document.body.appendChild(dlg);
    video = dlg.querySelector('video'); aviso = dlg.querySelector('.esc-aviso');
    dlg.querySelector('.esc-x').addEventListener('click', cerrar);
    dlg.addEventListener('close', apagar);
  }
  function apagar() {
    activo = false;
    if (flujo) { flujo.getTracks().forEach(function (t) { t.stop(); }); flujo = null; }
    if (video) video.srcObject = null;
  }
  function cerrar() { if (dlg.open) dlg.close(); apagar(); }
  function decir(texto, clase) { aviso.textContent = texto; aviso.className = 'esc-aviso ' + (clase || ''); }

  function cargarLector() {
    if (detector) return Promise.resolve();
    var nativo = 'BarcodeDetector' in window
      ? window.BarcodeDetector.getSupportedFormats().then(function (f) { return f.indexOf('qr_code') >= 0; }, function () { return false; })
      : Promise.resolve(false);
    return nativo.then(function (hay) {
      if (hay) {
        var d = new window.BarcodeDetector({ formats: ['qr_code'] });
        detector = function (v) { return d.detect(v).then(function (r) { return r.length ? r[0].rawValue : ''; }); };
        return;
      }
      return new Promise(function (ok, mal) {
        var s = document.createElement('script');
        s.src = base + 'jsqr.min.js'; s.onload = ok; s.onerror = mal; document.head.appendChild(s);
      }).then(function () {
        detector = function (v) {
          var escala = Math.min(1, 640 / Math.max(v.videoWidth, v.videoHeight));
          lienzo.width = Math.round(v.videoWidth * escala); lienzo.height = Math.round(v.videoHeight * escala);
          var c = lienzo.getContext('2d', { willReadFrequently: true });
          c.drawImage(v, 0, 0, lienzo.width, lienzo.height);
          var i = c.getImageData(0, 0, lienzo.width, lienzo.height);
          var r = window.jsQR(i.data, i.width, i.height, { inversionAttempts: 'dontInvert' });
          return Promise.resolve(r ? r.data : '');
        };
      });
    });
  }

  window.abrirEscaner = function (op) {
    if (!dlg) armar();
    dlg.querySelector('.esc-cab b').textContent = op.titulo;
    decir('Abriendo la cámara…');
    dlg.showModal();
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      decir('Este navegador no permite usar la cámara. Buscá por DNI o apellido.', 'mal'); return;
    }
    activo = true;
    var ultimo = '', cuando = 0;
    function mirar() {
      if (!activo) return;
      if (video.readyState < 2) { setTimeout(mirar, 120); return; }
      detector(video).catch(function () { return ''; }).then(function (texto) {
        if (!activo) return;
        // el mismo codigo no se vuelve a consultar hasta 3 segundos despues (queda delante de la camara)
        if (!texto || (texto === ultimo && Date.now() - cuando < 3000)) { setTimeout(mirar, 120); return; }
        ultimo = texto;
        if (navigator.vibrate) navigator.vibrate(60);
        decir('Leído, buscando…');
        Promise.resolve(op.alLeer(texto)).catch(function () { return 'No se pudo consultar: revisá la señal y volvé a leerlo.'; })
          .then(function (error) {
            cuando = Date.now();
            if (!error) { cerrar(); return; }
            if (navigator.vibrate) navigator.vibrate([80, 60, 80]);
            decir(error, 'mal'); setTimeout(mirar, 300);
          });
      });
    }
    Promise.all([navigator.mediaDevices.getUserMedia({ audio: false, video: { facingMode: 'environment', width: { ideal: 1280 } } }), cargarLector()])
      .then(function (r) {
        if (!activo) { r[0].getTracks().forEach(function (t) { t.stop(); }); return; }
        flujo = r[0]; video.srcObject = flujo;
        return video.play().then(function () { decir(op.ayuda || 'Apuntá al código QR.'); mirar(); });
      })
      .catch(function (e) {
        decir(e && e.name === 'NotAllowedError'
          ? 'Falta el permiso para usar la cámara. Activalo en los ajustes del navegador para este sitio y volvé a tocar Escanear.'
          : 'No se pudo abrir la cámara. Buscá por DNI o apellido.', 'mal');
      });
  };
})();
