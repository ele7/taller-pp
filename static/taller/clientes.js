(function () {
  const filtros = document.getElementById('cl-filtros');
  const resultados = document.getElementById('cl-resultados');
  const aviso = document.getElementById('cl-aviso');
  if (!filtros || !resultados) return;
  let solicitud, espera;

  function actualizarSeleccion() {
    const todos = resultados.querySelector('[data-cl-todos]');
    if (!todos) return;
    const filas = [...resultados.querySelectorAll('input[name="cliente"]')];
    const marcadas = filas.filter(fila => fila.checked).length;
    todos.hidden = false;
    todos.checked = marcadas === filas.length;
    todos.indeterminate = marcadas > 0 && !todos.checked;
    resultados.querySelector('[data-cl-exportar]').disabled = !marcadas;
    resultados.querySelector('[data-cl-seleccion]').textContent = marcadas ? marcadas + ' en esta página' : '';
  }

  async function cargar(url, historial) {
    solicitud?.abort();
    const actual = new AbortController();
    solicitud = actual;
    resultados.setAttribute('aria-busy', 'true');
    try {
      const respuesta = await fetch(url, { headers: { 'X-Taller-Partial': 'clientes' }, signal: actual.signal });
      if (respuesta.redirected) {
        window.location.assign(respuesta.url);
        return;
      }
      if (!respuesta.ok) throw new Error('No se pudo cargar');
      resultados.innerHTML = await respuesta.text();
      actualizarSeleccion();
      aviso.classList.add('solo-lectores');
      aviso.textContent = resultados.querySelector('[data-cl-cantidad]').textContent;
      if (historial === 'pagina') {
        window.history.pushState(null, '', url);
        resultados.tabIndex = -1;
        resultados.focus({ preventScroll: true });
      } else if (historial === 'filtro') window.history.replaceState(null, '', url);
    } catch (error) {
      if (error.name !== 'AbortError') {
        aviso.classList.remove('solo-lectores');
        aviso.textContent = 'No pudimos actualizar el listado. Intenta buscar de nuevo.';
      }
    } finally {
      if (solicitud === actual) resultados.removeAttribute('aria-busy');
    }
  }

  function aplicar() {
    clearTimeout(espera);
    const url = new URL(filtros.action);
    for (const [clave, valor] of new FormData(filtros)) {
      if (valor && !(clave === 'filas' && valor === '10')) url.searchParams.set(clave, valor);
    }
    cargar(url, 'filtro');
  }

  filtros.addEventListener('submit', event => { event.preventDefault(); aplicar(); });
  filtros.addEventListener('change', event => { if (event.target.matches('select')) aplicar(); });
  filtros.elements.q.addEventListener('input', event => {
    if (event.isComposing) return;
    clearTimeout(espera);
    espera = setTimeout(aplicar, 250);
  });
  resultados.addEventListener('click', event => {
    const enlace = event.target.closest('[data-cl-pagina]');
    if (!enlace || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    clearTimeout(espera);
    cargar(new URL(enlace.href), 'pagina');
  });
  resultados.addEventListener('change', event => {
    if (event.target.matches('[data-cl-todos]')) {
      resultados.querySelectorAll('input[name="cliente"]').forEach(fila => { fila.checked = event.target.checked; });
    }
    actualizarSeleccion();
  });
  window.addEventListener('popstate', () => {
    clearTimeout(espera);
    const url = new URL(window.location.href);
    for (const campo of filtros.elements) {
      if (campo.name) campo.value = url.searchParams.get(campo.name) ?? (campo.name === 'filas' ? '10' : '');
    }
    cargar(url);
  });
  actualizarSeleccion();
})();