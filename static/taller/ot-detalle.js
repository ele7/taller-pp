(function () {
  const ficha = document.querySelector('.ot-ficha');
  if (!ficha) return;
  const paneles = [...ficha.querySelectorAll('[data-ot-panel]')];
  const enlaces = ficha.querySelectorAll('.ot-secciones a');

  function activarPanel(desplazar) {
    const destino = document.getElementById(window.location.hash.slice(1));
    const activo = destino?.closest('[data-ot-panel]') || paneles[0];
    for (const panel of paneles) panel.hidden = panel !== activo;
    for (const enlace of enlaces) {
      if (enlace.hash === '#' + activo.id) enlace.setAttribute('aria-current', 'location');
      else enlace.removeAttribute('aria-current');
    }
    if (desplazar && destino && destino !== activo) destino.scrollIntoView({ block: 'start' });
    else if (desplazar) ficha.scrollIntoView({ block: 'start' });
  }

  const mensaje = ficha.parentElement.querySelector(':scope > .mensaje');
  activarPanel(!!window.location.hash && !mensaje);
  if (mensaje && window.location.hash) {
    window.requestAnimationFrame(() => mensaje.scrollIntoView({ block: 'start' }));
  }
  window.addEventListener('hashchange', () => activarPanel(true));

  function guardarBorrador(campos, aviso, confirmacion) {
    const prefijo = 'ot-borrador:' + ficha.dataset.usuario + ':' + ficha.dataset.ot + ':';
    try {
      for (const campo of campos) {
        const clave = prefijo + campo.id;
        if (confirmacion) sessionStorage.removeItem(clave);
        else {
          const anterior = sessionStorage.getItem(clave);
          if (anterior !== null) {
            campo.value = anterior;
            aviso.textContent = 'Borrador recuperado de esta pestaña.';
          }
        }
        campo.addEventListener('input', () => {
          try {
            if (campo.value === campo.defaultValue) sessionStorage.removeItem(clave);
            else sessionStorage.setItem(clave, campo.value);
            aviso.textContent = campos.some(entrada => entrada.value !== entrada.defaultValue)
              ? 'Borrador guardado en esta pestaña.' : '';
          } catch {
            aviso.textContent = 'Guarda los cambios antes de salir de esta página.';
          }
        });
      }
    } catch {
      // El guardado normal funciona sin almacenamiento del navegador.
    }
  }

  const url = new URL(window.location.href);
  guardarBorrador([document.getElementById('ot-nota')], document.getElementById('ot-borrador'),
                  ficha.dataset.notaGuardada === '1');
  for (const form of ficha.querySelectorAll('[data-equipo-borrador]')) {
    guardarBorrador([...form.querySelectorAll('textarea')], form.querySelector('[data-aviso-borrador]'),
                    url.searchParams.get('diagnostico') === form.dataset.equipoBorrador);
  }
  if (url.searchParams.has('nota') || url.searchParams.has('diagnostico')) {
    url.searchParams.delete('nota');
    url.searchParams.delete('diagnostico');
    window.history.replaceState(null, '', url);
  }
})();
