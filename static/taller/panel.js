(function () {
  const busqueda = document.getElementById('buscador-global');
  const lupa = document.querySelector('.lupa-movil');
  const barra = document.getElementById('barra-superior');
  const cuenta = document.querySelector('.cuenta-taller');
  const movil = window.matchMedia('(max-width: 47.99rem)');
  function mostrarBusqueda(mostrar) {
    barra.classList.toggle('busqueda-colapsada', !mostrar);
    lupa.setAttribute('aria-expanded', String(mostrar));
  }
  function ajustarBarra() {
    lupa.hidden = !movil.matches;
    if (movil.matches) lupa.after(cuenta);
    else barra.append(cuenta);
    mostrarBusqueda(!movil.matches);
  }
  if (lupa && barra && cuenta) {
    ajustarBarra();
    movil.addEventListener('change', ajustarBarra);
    lupa.addEventListener('click', () => {
      const abrir = barra.classList.contains('busqueda-colapsada');
      mostrarBusqueda(abrir);
      if (abrir) busqueda.focus();
    });
  }
  document.addEventListener('keydown', function (event) {
    if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'k' && busqueda) {
      event.preventDefault();
      if (lupa) mostrarBusqueda(true);
      busqueda.focus(); busqueda.select();
    }
    if (event.key === 'Escape') document.querySelectorAll('.cuenta-taller[open]').forEach(menu => { menu.open = false; });
  });
  document.querySelectorAll('[data-ordenar]').forEach(form => {
    form.querySelector('select').addEventListener('change', () => form.requestSubmit());
  });
  document.querySelectorAll('[data-guardar-check]').forEach(form => {
    form.querySelector('input[type="checkbox"]').addEventListener('change', () => form.requestSubmit());
  });
  const rut = document.querySelector('#nueva-ot #id_rut');
  if (rut) {
    rut.addEventListener('blur', () => {
      const limpio = rut.value.replace(/[^0-9kK]/g, '').toUpperCase();
      if (!limpio) { rut.setCustomValidity(''); return; }
      const cuerpo = limpio.slice(0, -1);
      const suma = [...cuerpo].reverse().reduce((n, digito, i) => n + Number(digito) * (2 + i % 6), 0);
      const valido = /^[1-9][0-9]{6,7}$/.test(cuerpo) && '0123456789K0'[11 - suma % 11] === limpio.slice(-1);
      if (valido) rut.value = cuerpo.replace(/\B(?=(\d{3})+(?!\d))/g, '.') + '-' + limpio.slice(-1);
      rut.setCustomValidity(valido ? '' : 'Revisa el RUT y su dígito verificador.');
      if (!valido) rut.reportValidity();
    });
    rut.addEventListener('input', () => rut.setCustomValidity(''));
  }
  document.addEventListener('click', function (event) {
    document.querySelectorAll('.cuenta-taller[open]').forEach(menu => { if (!menu.contains(event.target)) menu.open = false; });
  });
})();
