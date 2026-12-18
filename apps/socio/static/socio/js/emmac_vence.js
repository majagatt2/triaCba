/* Propone el vencimiento del EMMAC al cargar la emision (18/12/2026).
   Regimen nuevo (emisiones desde data-cumple-desde): primer cumpleanios despues de la emision.
   Antes: emision + 365 dias. Es solo una propuesta: el atleta la corrige con lo que dice el certificado.
   El contenedor lleva data-nacimiento (AAAA-MM-DD); si esta vacio, se usa el campo id_fechaNacimiento
   del mismo formulario (inscripcion sin cuenta). */
(function () {
  function iso(d) { return d.toISOString().slice(0, 10); }
  function fecha(t) { var p = (t || '').split('-'); return p.length === 3 ? new Date(Date.UTC(+p[0], +p[1] - 1, +p[2])) : null; }
  function cumpleEn(anio, nac) {
    var d = new Date(Date.UTC(anio, nac.getUTCMonth(), nac.getUTCDate()));
    if (d.getUTCMonth() !== nac.getUTCMonth()) d = new Date(Date.UTC(anio, 1, 28));   // 29/02
    return d;
  }
  function sugerido(emision, nac, desde) {
    if (nac && desde && emision >= desde) {
      var c = cumpleEn(emision.getUTCFullYear(), nac);
      if (c <= emision) c = cumpleEn(emision.getUTCFullYear() + 1, nac);
      return c;
    }
    return new Date(emision.getTime() + 365 * 864e5);
  }
  document.querySelectorAll('[data-emmac-caja]').forEach(function (caja) {
    var em = caja.querySelector('[data-emmac="emision"]'), ve = caja.querySelector('[data-emmac="vencimiento"]');
    var nota = caja.querySelector('[data-emmac="nota"]');
    if (!em || !ve) return;
    var propuesto = '';
    em.addEventListener('change', function () {
      var e = fecha(em.value);
      if (!e) return;
      var nacTxt = caja.getAttribute('data-nacimiento') || ((caja.closest('form') || document).querySelector('#id_fechaNacimiento') || {}).value;
      var s = iso(sugerido(e, fecha(nacTxt), fecha(caja.getAttribute('data-cumple-desde'))));
      if (!ve.value || ve.value === propuesto) {
        ve.value = s; propuesto = s;
        if (nota) nota.hidden = false;
      }
    });
    ve.addEventListener('input', function () { if (nota) nota.hidden = ve.value !== propuesto; });
  });
})();
