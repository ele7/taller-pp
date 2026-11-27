(function () {
  function conectarEditor(root) {
    if (root.dataset.conectado) return;
    root.dataset.conectado = 'si';
    const total = root.querySelector('[name$="-TOTAL_FORMS"]');
    const servicios = JSON.parse(root.querySelector('script[type="application/json"]').textContent);
    const avisar = () => root.dispatchEvent(new CustomEvent('lineas:cambio', { bubbles: true }));
    const moneda = new Intl.NumberFormat('es-CL', { style: 'currency', currency: 'CLP', maximumFractionDigits: 0 });
    function conectar(fila) {
      const tipo = fila.querySelector('select[name$="-tipo"]');
      const servicio = fila.querySelector('select[name$="-servicio"]');
      const borrada = fila.querySelector('[name$="-DELETE"]');
      const opciones = fila.querySelector('.linea-opciones');
      const botonOpciones = fila.querySelector('[data-opciones-linea]');
      const deshacer = fila.querySelector('.linea-deshacer');
      function actualizarSubtotal() {
        const precio = fila.querySelector('[name$="-valor_unitario"]').value;
        const cantidad = Number(fila.querySelector('[name$="-cantidad"]').value);
        const detalle = fila.querySelector('[name$="-descripcion"]').value;
        fila.querySelector('[data-subtotal-linea]').value = borrada && borrada.checked ? '—' : precio === '' ? (detalle || servicio.value ? 'Por definir' : '—') : moneda.format(Math.round(cantidad * Number(precio)));
      }
      function marcarBorrada(valor) {
        borrada.checked = valor;
        fila.classList.toggle('linea-eliminada', valor);
        deshacer.hidden = !valor;
        actualizarSubtotal();
        avisar();
      }
      botonOpciones.addEventListener('click', function () {
        opciones.hidden = !opciones.hidden;
        botonOpciones.setAttribute('aria-expanded', String(!opciones.hidden));
      });
      if (borrada) {
        fila.querySelector('[data-quitar-linea]').addEventListener('click', () => marcarBorrada(true));
        fila.querySelector('[data-deshacer-linea]').addEventListener('click', () => marcarBorrada(false));
        marcarBorrada(borrada.checked);
      }
      fila.addEventListener('input', actualizarSubtotal);
      fila.addEventListener('change', actualizarSubtotal);
      function ubicar() {
        fila.querySelector('.campo-procedencia').hidden = tipo.value !== 'repuesto';
        if (tipo.value) root.querySelector('[data-tipo-lineas="' + tipo.value + '"]').appendChild(fila);
        actualizarSubtotal();
        avisar();
      }
      tipo.addEventListener('change', ubicar);
      servicio.addEventListener('change', function () {
        const dato = servicios[servicio.value];
        if (!dato) return;
        const descripcion = fila.querySelector('[name$="-descripcion"]');
        const codigo = fila.querySelector('[name$="-codigo"]');
        const precio = fila.querySelector('[name$="-valor_unitario"]');
        if (!descripcion.value) descripcion.value = dato.nombre;
        if (!codigo.value) codigo.value = dato.codigo || '';
        if (!precio.value && dato.precio !== null) precio.value = dato.precio;
        tipo.value = dato.tipo;
        ubicar();
      });
      ubicar();
    }
    function agregarLinea(tipo, servicioId) {
      const fragmento = document.createElement('div');
      fragmento.innerHTML = root.querySelector('[data-plantilla-linea]').innerHTML.replace(/__linea__|__prefix__/g, total.value);
      const fila = fragmento.firstElementChild;
      fila.querySelector('[name$="-tipo"]').value = tipo;
      root.querySelector('[data-tipo-lineas="' + tipo + '"]').appendChild(fila);
      total.value = Number(total.value) + 1;
      conectar(fila);
      if (servicioId) {
        const servicio = fila.querySelector('[name$="-servicio"]');
        servicio.value = servicioId;
        servicio.dispatchEvent(new Event('change', { bubbles: true }));
      }
      fila.querySelector('[name$="-descripcion"]').focus();
    }
    root.querySelectorAll('[data-agregar-linea]').forEach(boton => {
      boton.addEventListener('click', () => agregarLinea(boton.dataset.agregarLinea, boton.dataset.servicioLinea));
    });
    const buscador = root.querySelector('[data-buscar-repuesto]');
    if (buscador) {
      const resultados = root.querySelector('[data-resultados-repuestos]');
      const normalizar = texto => texto.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase();
      buscador.addEventListener('keydown', event => {
        if (event.key === 'Enter') {
          event.preventDefault();
          resultados.querySelector('button')?.click();
        }
      });
      buscador.addEventListener('input', () => {
        resultados.replaceChildren();
        const q = normalizar(buscador.value.trim());
        if (!q) return;
        const coincidencias = Object.entries(servicios).filter(([, dato]) =>
          dato.tipo === 'repuesto' && normalizar(dato.nombre + ' ' + dato.codigo).includes(q)
        ).slice(0, 8);
        for (const [id, dato] of coincidencias) {
          const boton = document.createElement('button');
          boton.type = 'button';
          boton.className = 'btn';
          boton.textContent = dato.codigo ? dato.nombre + ' · ' + dato.codigo : dato.nombre;
          boton.addEventListener('click', () => {
            buscador.value = '';
            resultados.replaceChildren();
            agregarLinea('repuesto', id);
          });
          resultados.append(boton);
        }
        if (!coincidencias.length) resultados.textContent = 'Sin coincidencias.';
      });
    }
    root.addEventListener('input', avisar);
    root.addEventListener('change', avisar);
    root.querySelectorAll('.linea-editor').forEach(conectar);
  }
  window.conectarEditorLineas = conectarEditor;
  document.querySelectorAll('[data-editor-lineas]').forEach(conectarEditor);
})();
