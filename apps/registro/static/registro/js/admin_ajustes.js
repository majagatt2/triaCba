// Ajustes propios del admin del portal.
(function () {
  // adentro de la ventana emergente del portal (ventana.js) no hace falta el encabezado
  try { if (window.frameElement && window.frameElement.id === 'ventana-marco') document.documentElement.classList.add('en-ventana'); } catch (e) {}

  // El menu lateral arranca cerrado (deja mas lugar para las tablas). Si alguien lo abre con el boton «,
  // Django recuerda su eleccion y se respeta.
  try {
    if (localStorage.getItem('django.admin.navSidebarIsOpen') === null) {
      localStorage.setItem('django.admin.navSidebarIsOpen', 'false');
    }
  } catch (e) {}

  // Filtros que no son desplegables: Django pone el titulo (h3) y las opciones (ul) sueltos;
  // se agrupan de a pares para poder acomodarlos en la barra de arriba.
  document.addEventListener('DOMContentLoaded', function () {
    var f = document.getElementById('changelist-filter');
    if (!f) return;
    f.querySelectorAll(':scope > h3').forEach(function (h) {
      var ul = h.nextElementSibling;
      if (!ul || ul.tagName !== 'UL') return;
      var g = document.createElement('div');
      g.className = 'filtro-grupo';
      h.parentNode.insertBefore(g, h);
      g.appendChild(h);
      g.appendChild(ul);
    });
  });
})();
