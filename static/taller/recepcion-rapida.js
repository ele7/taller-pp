(function () {
  const form = document.querySelector('[data-recepcion-rapida]');
  if (!form) return;
  const porId = id => document.getElementById(id);
  const json = id => JSON.parse(porId(id).textContent);
  const api = form.dataset.clientesUrl;
  const cliente = porId('id_cliente');
  const maquina = porId('id_form-0-maquina');
  const clienteNuevo = porId('cliente-nuevo');
  const maquinaNueva = porId('maquina-nueva');
  const buscar = porId('buscar-cliente');
  const resultados = porId('resultados-clientes');
  const seleccionado = porId('cliente-seleccionado');
  const contacto = porId('cliente-contacto');
  const tarjeta = porId('cliente-resumen');
  const dialogo = porId('dialogo-cliente');
  const guardar = form.querySelector('.recepcion-guardar button');
  const editarNuevo = porId('editar-nuevo');
  const nombre = porId('id_nombre');
  const camposCliente = [...clienteNuevo.querySelectorAll('input, select, textarea')];
  const chips = porId('chips-maquinas');
  const historial = porId('historial-recepcion');
  const selectorCliente = porId('selector-cliente');
  const selectorMaquina = porId('selector-maquina');
  const recepcionCompleta = porId('recepcion-completa');
  const buscarMaquina = porId('buscar-maquina');
  const tipo = porId('id_form-0-tipo');
  const marca = porId('id_form-0-marca');
  const modelo = porId('id_form-0-modelo');
  const otraMarca = porId('otra-marca');
  const modelos = porId('modelos-anteriores');
  const fallas = json('recepcion-fallas');
  const fallasComunes = json('recepcion-fallas-comunes');
  const normalizar = texto => texto.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase();
  const soportaModal = typeof dialogo.showModal === 'function';
  let solicitudClientes, solicitudMaquinas, solicitudModelos, demora, demoraModelos;
  let maquinasCliente = [];
  let datosCliente = json('recepcion-cliente-inicial');
  let nuevoConfirmado = clienteNuevo.dataset.intento === 'nuevo';
  let valoresAntes = [];

  if (soportaModal) {
    nombre.setAttribute('autofocus', '');
    dialogo.querySelector('[data-campos-cliente]').append(clienteNuevo);
  }

  async function consultar(url, signal) {
    const respuesta = await fetch(url, { signal, headers: { Accept: 'application/json' } });
    if (!respuesta.ok) throw new Error('No se pudo consultar');
    return respuesta.json();
  }

  function boton(texto, accion) {
    const nodo = document.createElement('button');
    nodo.type = 'button';
    nodo.className = 'btn';
    nodo.textContent = texto;
    nodo.addEventListener('click', accion);
    return nodo;
  }

  function mostrarFallas(tipoEquipo) {
    const disponibles = fallas[tipoEquipo] || fallasComunes;
    for (const etiqueta of porId('fallas-frecuentes').querySelectorAll('label')) {
      const entrada = etiqueta.querySelector('input');
      etiqueta.hidden = !entrada.checked && !disponibles.includes(entrada.value);
    }
  }

  function seleccionarMaquina(id) {
    maquina.value = id;
    const equipo = maquinasCliente.find(m => String(m.id) === id);
    maquinaNueva.hidden = !!id;
    historial.textContent = equipo ? [equipo.nombre, equipo.serie ? 'Serie ' + equipo.serie : '',
      equipo.visitas === 0 ? 'Primera vez en el taller' :
        equipo.visitas === 1 ? '1 visita anterior' : equipo.visitas + ' visitas anteriores'
    ].filter(Boolean).join(' · ') : '';
    for (const chip of chips.children) chip.setAttribute('aria-pressed', String(chip.value === id));
    mostrarFallas(equipo?.tipo || tipo.value);
  }

  function listarMaquinas() {
    const q = normalizar(buscarMaquina.value.trim());
    chips.replaceChildren();
    for (const m of maquinasCliente.filter(m => normalizar(m.nombre + ' ' + m.serie).includes(q))) {
      const id = String(m.id);
      const chip = boton(m.nombre + (m.serie ? ' · ' + m.serie : ''), () => seleccionarMaquina(id));
      chip.value = id;
      chip.setAttribute('aria-pressed', String(maquina.value === id));
      chips.append(chip);
    }
    if (!chips.children.length && cliente.value) {
      const mensaje = document.createElement('span');
      mensaje.className = 'suave';
      mensaje.textContent = q ? 'Sin equipos que coincidan.' : 'El cliente todavía no tiene equipos registrados.';
      chips.append(mensaje);
    }
  }

  async function cargarMaquinas(id, actual = '') {
    solicitudMaquinas?.abort();
    maquinasCliente = [];
    chips.replaceChildren();
    buscarMaquina.value = '';
    porId('busqueda-maquina').hidden = !id;
    chips.hidden = !id;
    selectorMaquina.hidden = !selectorMaquina.querySelector('.errorlist');
    seleccionarMaquina(actual);
    if (!id) return;
    solicitudMaquinas = new AbortController();
    try {
      const datos = await consultar(api + encodeURIComponent(id) + '/maquinas/', solicitudMaquinas.signal);
      maquinasCliente = datos.maquinas;
      maquina.options.length = 1;
      for (const m of maquinasCliente) maquina.add(new Option(m.nombre, String(m.id)));
      seleccionarMaquina(maquinasCliente.some(m => String(m.id) === actual) ? actual : '');
      listarMaquinas();
    } catch (error) {
      if (error.name !== 'AbortError') historial.textContent = 'No se pudieron cargar los equipos. Vuelve a seleccionar al cliente para reintentar.';
    }
  }

  function mostrarCliente() {
    const registrado = !!cliente.value;
    tarjeta.hidden = !registrado && !nuevoConfirmado;
    seleccionado.textContent = registrado ? datosCliente?.nombre || cliente.selectedOptions[0]?.text : nombre.value.trim();
    contacto.textContent = registrado
      ? [datosCliente?.rut, datosCliente?.telefono, datosCliente?.correo].filter(Boolean).join(' · ')
      : [porId('id_rut').value, porId('id_telefono').value].filter(Boolean).join(' · ');
    editarNuevo.hidden = registrado || !nuevoConfirmado;
    selectorCliente.hidden = !selectorCliente.querySelector('.errorlist');
    for (const campo of camposCliente) campo.disabled = registrado;
    if (!soportaModal) clienteNuevo.hidden = registrado || !nuevoConfirmado;
  }

  function elegirCliente(id, datos, actual = '') {
    cliente.value = id;
    datosCliente = datos;
    const urlCompleta = new URL(recepcionCompleta.href);
    if (id) urlCompleta.searchParams.set('cliente', id);
    else urlCompleta.searchParams.delete('cliente');
    recepcionCompleta.href = urlCompleta.href;
    mostrarCliente();
    resultados.replaceChildren();
    cargarMaquinas(id, actual);
  }

  function abrirCliente() {
    valoresAntes = camposCliente.map(campo => campo.value);
    for (const campo of camposCliente) campo.disabled = false;
    porId('error-cliente-modal').hidden = true;
    if (soportaModal) {
      dialogo.returnValue = '';
      dialogo.showModal();
    } else {
      nuevoConfirmado = true;
      elegirCliente('', null);
      nombre.focus();
    }
  }

  function confirmarCliente() {
    if (!nombre.value.trim()) {
      porId('error-cliente-modal').hidden = false;
      nombre.focus();
      return;
    }
    dialogo.close('usar');
  }

  dialogo.addEventListener('close', () => {
    if (dialogo.returnValue === 'usar') {
      nuevoConfirmado = true;
      elegirCliente('', null);
    } else {
      camposCliente.forEach((campo, indice) => { campo.value = valoresAntes[indice]; });
      mostrarCliente();
    }
    dialogo.returnValue = '';
  });
  porId('cancelar-cliente').addEventListener('click', () => dialogo.close());
  porId('usar-cliente').addEventListener('click', confirmarCliente);
  porId('alta-cliente').addEventListener('click', abrirCliente);
  editarNuevo.addEventListener('click', abrirCliente);
  porId('quitar-cliente').addEventListener('click', () => {
    nuevoConfirmado = false;
    camposCliente.forEach(campo => { campo.value = ''; });
    elegirCliente('', null);
    buscar.focus();
  });
  form.addEventListener('submit', event => {
    if (dialogo.open) {
      event.preventDefault();
      confirmarCliente();
    } else if (!cliente.value && !nuevoConfirmado) {
      event.preventDefault();
      abrirCliente();
    } else if (guardar.disabled) {
      event.preventDefault();
    } else {
      guardar.disabled = true;
      guardar.textContent = 'Guardando…';
    }
  });
  window.addEventListener('pageshow', () => {
    guardar.disabled = false;
    guardar.textContent = 'Guardar y crear OT';
  });

  function buscarClientes() {
    clearTimeout(demora);
    solicitudClientes?.abort();
    resultados.replaceChildren();
    const q = buscar.value.trim();
    if (!q) return;
    demora = setTimeout(async () => {
      solicitudClientes = new AbortController();
      try {
        const datos = await consultar(api + '?' + new URLSearchParams({ q }), solicitudClientes.signal);
        for (const c of datos.clientes) {
          const fila = document.createElement('li');
          fila.append(boton([c.nombre, c.rut, c.telefono, c.correo].filter(Boolean).join(' · '), () => {
            buscar.value = '';
            nuevoConfirmado = false;
            camposCliente.forEach(campo => { campo.value = ''; });
            cliente.options.length = 1;
            cliente.add(new Option(c.nombre, String(c.id)));
            elegirCliente(String(c.id), c);
            buscar.focus();
          }));
          resultados.append(fila);
        }
        if (!datos.clientes.length) {
          const fila = document.createElement('li');
          fila.textContent = 'Sin coincidencias';
          resultados.append(fila);
        }
      } catch (error) {
        if (error.name !== 'AbortError') {
          const fila = document.createElement('li');
          fila.textContent = 'No se pudo buscar. Inténtalo de nuevo.';
          resultados.append(fila);
        }
      }
    }, 180);
  }

  buscar.addEventListener('input', buscarClientes);
  buscar.addEventListener('keydown', event => {
    const primera = resultados.querySelector('button');
    if (event.key === 'Enter' && !event.isComposing) {
      event.preventDefault();
      if (resultados.querySelectorAll('button').length === 1) primera.click();
    }
    if (event.key === 'ArrowDown' && primera) {
      event.preventDefault();
      primera.focus();
    }
    if (event.key === 'Escape') {
      clearTimeout(demora);
      solicitudClientes?.abort();
      resultados.replaceChildren();
    }
  });
  cliente.addEventListener('change', () => elegirCliente(cliente.value, datosCliente));
  maquina.addEventListener('change', () => seleccionarMaquina(maquina.value));
  buscarMaquina.addEventListener('input', listarMaquinas);
  porId('alta-maquina').addEventListener('click', () => {
    seleccionarMaquina('');
    tipo.focus();
  });
  tipo.addEventListener('change', () => mostrarFallas(tipo.value));
  porId('fallas-frecuentes').addEventListener('change', () => {
    mostrarFallas(maquinasCliente.find(m => String(m.id) === maquina.value)?.tipo || tipo.value);
  });

  marca.options[0].textContent = 'Seleccionar marca';
  marca.add(new Option('Otra', '__otra__'));
  if (porId('id_form-0-marca_nueva').value) marca.value = '__otra__';
  const opcionesMarca = [...marca.options];
  function actualizarMarca() {
    otraMarca.hidden = marca.value !== '__otra__';
    porId('id_form-0-marca_nueva').disabled = otraMarca.hidden;
    sugerirModelo();
  }
  function sugerirModelo() {
    clearTimeout(demoraModelos);
    solicitudModelos?.abort();
    modelos.replaceChildren();
    if (!/^\d+$/.test(marca.value)) return;
    const destino = form.dataset.modelosUrl.replace(/\/0\/modelos\/$/, '/' + marca.value + '/modelos/');
    demoraModelos = setTimeout(async () => {
      solicitudModelos = new AbortController();
      try {
        const datos = await consultar(destino + '?' + new URLSearchParams({ q: modelo.value.trim() }), solicitudModelos.signal);
        for (const v of datos.modelos) modelos.append(new Option(v, v));
      } catch (error) {
        // El modelo se puede escribir manualmente.
      }
    }, 160);
  }
  porId('buscar-marca').addEventListener('input', event => {
    const q = normalizar(event.target.value.trim());
    const seleccion = marca.value;
    marca.replaceChildren(...opcionesMarca.filter(o => !o.value || o.value === '__otra__' ||
        o.value === seleccion || normalizar(o.textContent).includes(q)));
    marca.value = seleccion;
  });
  porId('filtro-marcas').hidden = false;
  modelo.setAttribute('list', modelos.id);
  modelo.addEventListener('input', sugerirModelo);
  marca.addEventListener('change', actualizarMarca);
  actualizarMarca();

  const archivo = porId('id_foto');
  const camara = porId('foto-camara');
  const zona = porId('zona-foto');
  const estadoFoto = porId('estado-foto');
  function indicarFoto(entrada, alternativa) {
    if (entrada.files.length) alternativa.value = '';
    estadoFoto.textContent = entrada.files[0] ? 'Foto seleccionada: ' + entrada.files[0].name : '';
  }
  archivo.addEventListener('change', () => indicarFoto(archivo, camara));
  camara.addEventListener('change', () => indicarFoto(camara, archivo));
  zona.addEventListener('dragover', event => {
    if (Array.from(event.dataTransfer.types).includes('Files')) {
      event.preventDefault();
      event.dataTransfer.dropEffect = 'copy';
      zona.classList.add('arrastrando');
    }
  });
  zona.addEventListener('dragleave', () => zona.classList.remove('arrastrando'));
  zona.addEventListener('drop', event => {
    event.preventDefault();
    zona.classList.remove('arrastrando');
    if (event.dataTransfer.files.length !== 1) {
      estadoFoto.textContent = 'Selecciona una sola foto.';
      return;
    }
    try {
      archivo.files = event.dataTransfer.files;
      indicarFoto(archivo, camara);
    } catch (error) {
      estadoFoto.textContent = 'Usa el selector de archivos para agregar la foto.';
    }
  });

  porId('busqueda-cliente').hidden = false;
  elegirCliente(cliente.value, datosCliente, maquina.value);
  if (!cliente.value && nuevoConfirmado && clienteNuevo.dataset.error) abrirCliente();
})();
