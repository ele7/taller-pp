(function () {
  const form = document.getElementById('nueva-ot');
  if (!form) return;
  const packs = JSON.parse(document.getElementById('catalogo-packs').textContent);
  const maquinas = JSON.parse(document.getElementById('catalogo-maquinas').textContent);
  const contenedor = document.getElementById('maquinas');
  const total = document.getElementById('id_form-TOTAL_FORMS');
  const boton = document.getElementById('agregar');
  const maximo = Number(document.getElementById('id_form-MAX_NUM_FORMS').value);
  const moneda = new Intl.NumberFormat('es-CL', { style: 'currency', currency: 'CLP', maximumFractionDigits: 0 });
  const numero = valor => Number(String(valor).replace(',', '.')) || 0;
  const cliente = document.getElementById('id_cliente');
  const clientes = JSON.parse(document.getElementById('catalogo-clientes').textContent);
  const buscador = document.getElementById('buscar-cliente');
  const resultados = document.getElementById('resultados-clientes');
  const seleccionado = document.getElementById('cliente-seleccionado');
  const normalizar = texto => texto.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase();
  const compacto = texto => normalizar(texto).replace(/[^a-z0-9]/g, '');
  function elegir(id) {
    cliente.value = id;
    buscador.value = '';
    resultados.replaceChildren();
    cliente.dispatchEvent(new Event('change', { bubbles: true }));
  }
  buscador.addEventListener('input', function () {
    resultados.replaceChildren();
    const consulta = normalizar(buscador.value.trim());
    if (!consulta) return;
    const codigo = compacto(consulta);
    const coincidencias = clientes.filter(c =>
      normalizar(c.nombre).includes(consulta) ||
      (codigo && (compacto(c.rut).includes(codigo) || compacto(c.telefono).includes(codigo)))
    ).slice(0, 8);
    coincidencias.forEach(c => {
      const li = document.createElement('li');
      const opcion = document.createElement('button');
      opcion.type = 'button';
      opcion.className = 'btn';
      opcion.textContent = [c.nombre, c.rut, c.telefono].filter(Boolean).join(' · ');
      opcion.addEventListener('click', () => { elegir(String(c.id)); buscador.focus(); });
      li.append(opcion);
      resultados.append(li);
    });
    if (!coincidencias.length) {
      const li = document.createElement('li');
      li.textContent = 'Sin coincidencias';
      resultados.append(li);
    }
  });
  buscador.addEventListener('keydown', event => {
    if (event.key === 'ArrowDown' && resultados.querySelector('button')) {
      event.preventDefault();
      resultados.querySelector('button').focus();
    }
    if (event.key === 'Escape') resultados.replaceChildren();
    if (event.key === 'Enter') {
      event.preventDefault();
      if (resultados.querySelectorAll('button').length === 1) resultados.querySelector('button').click();
    }
  });
  document.getElementById('alta-cliente').addEventListener('click', () => {
    elegir('');
    document.getElementById('id_nombre').focus();
  });
  document.getElementById('busqueda-cliente').hidden = false;
  document.getElementById('selector-cliente').hidden = !document.querySelector('#selector-cliente .errorlist');
  function sincronizarCliente() {
    document.getElementById('cliente-nuevo').hidden = !!cliente.value;
    seleccionado.textContent = cliente.value ? 'Cliente seleccionado: ' + cliente.selectedOptions[0].text : '';
    contenedor.querySelectorAll('.maquina').forEach(bloque => filtrarMaquinas(bloque, true));
  }
  cliente.addEventListener('change', sincronizarCliente);


  function campo(bloque, nombre) {
    const prefijo = bloque.querySelector('select[name$="-maquina"]').name.replace(/-maquina$/, '');
    return bloque.querySelector('[name="' + prefijo + '-' + nombre + '"]');
  }
  function filtrarMaquinas(bloque, limpiar) {
    const selector = campo(bloque, 'maquina');
    Array.from(selector.options).forEach(opcion => {
      const oculta = !!opcion.value && String(maquinas[opcion.value]?.cliente) !== cliente.value;
      opcion.hidden = oculta;
      opcion.disabled = oculta && (limpiar || !opcion.selected);
    });
    if (limpiar && selector.selectedOptions[0]?.disabled) selector.value = '';
    selector.dispatchEvent(new Event('change'));
  }
  function filtrarPacks(bloque) {
    const elegida = campo(bloque, 'maquina').value;
    const datos = maquinas[elegida] || { tipo: campo(bloque, 'tipo').value, marca: numero(campo(bloque, 'marca').value) };
    const seleccion = campo(bloque, 'pack');
    Array.from(seleccion.options).forEach(function (opcion) {
      const pack = packs[opcion.value];
      opcion.disabled = !!pack && ((pack.tipo && pack.tipo !== datos.tipo) || (pack.marca && pack.marca !== datos.marca));
    });
    if (seleccion.selectedOptions[0] && seleccion.selectedOptions[0].disabled) seleccion.value = '';
  }
  function actualizar() {
    const resumen = { repuestos: 0, mano_obra: 0 };
    let pendientes = 0;
    contenedor.querySelectorAll('.maquina').forEach(function (bloque) {
      let subtotal = 0;
      function sumar(tipo, cantidad, precio) {
        if (precio === null || precio === '') { pendientes++; return; }
        const valor = Math.round(numero(cantidad) * numero(precio));
        subtotal += valor;
        resumen[tipo === 'mano_obra' ? 'mano_obra' : 'repuestos'] += valor;
      }
      bloque.querySelectorAll('.linea-editor').forEach(function (fila) {
        const borrada = fila.querySelector('[name$="-DELETE"]');
        if (borrada && borrada.checked) return;
        const descripcion = fila.querySelector('[name$="-descripcion"]').value;
        const servicio = fila.querySelector('[name$="-servicio"]').value;
        const precio = fila.querySelector('[name$="-valor_unitario"]').value;
        const codigo = fila.querySelector('[name$="-codigo"]').value;
        if (!descripcion.trim() && !servicio && !codigo && precio === '') return;
        sumar(fila.querySelector('[name$="-tipo"]').value, fila.querySelector('[name$="-cantidad"]').value, precio);
      });
      const pack = packs[campo(bloque, 'pack').value];
      const previa = bloque.querySelector('[data-pack-previa]');
      previa.replaceChildren();
      if (pack) {
        const aviso = document.createElement('p');
        aviso.textContent = 'Estos componentes se agregarán a esta máquina al guardar:';
        const lista = document.createElement('ul');
        const cantidad = numero(campo(bloque, 'cantidad_pack').value || '1');
        pack.lineas.forEach(function (linea) {
          const unidades = numero(linea.cantidad) * cantidad;
          sumar(linea.tipo, unidades, linea.precio);
          const li = document.createElement('li');
          li.textContent = unidades + ' × ' + (linea.codigo ? linea.codigo + ' · ' : '') + linea.descripcion + ' · ' + (linea.tipo === 'mano_obra' ? 'Mano de obra' : 'Repuesto') + ' · ' + (linea.precio === null ? 'Por definir' : moneda.format(linea.precio) + ' c/u');
          lista.appendChild(li);
        });
        previa.append(aviso, lista);
      }
      bloque.querySelector('[data-subtotal-maquina]').value = moneda.format(subtotal);
    });
    resumen.subtotal = resumen.repuestos + resumen.mano_obra;
    resumen.descuento = numero(document.getElementById('id_descuento').value);
    resumen.neto = resumen.subtotal - resumen.descuento;
    resumen.total = Math.round(resumen.neto * 1.19);
    resumen.iva = resumen.total - resumen.neto;
    resumen.abono = numero(document.getElementById('id_abono').value);
    resumen.saldo = resumen.total - resumen.abono;
    form.querySelectorAll('[data-resumen]').forEach(output => { output.value = moneda.format(resumen[output.dataset.resumen]); });
    document.getElementById('aviso-totales').textContent = pendientes ? pendientes + ' línea(s) con precio por definir. Los totales son provisionales.' : 'Valores netos; el IVA se suma al final. El cálculo definitivo se valida al guardar.';
  }
  function conectar(bloque) {
    function sincronizar() {
      bloque.querySelector('.nueva').hidden = !!campo(bloque, 'maquina').value;
      const anterior = bloque.querySelector('[data-garantia-historial]');
      const datos = maquinas[campo(bloque, 'maquina').value];
      anterior.hidden = document.getElementById('id_tipo').value !== 'garantia' || !datos;
      anterior.textContent = datos?.ultima ? 'Última OT ' + datos.ultima_ot + ' · ' + datos.ultima.split('-').reverse().join('-') : 'Sin órdenes anteriores para esta máquina.';
      filtrarPacks(bloque);
      actualizar();
    }
    ['maquina', 'tipo', 'marca'].forEach(nombre => campo(bloque, nombre).addEventListener('change', sincronizar));
    document.getElementById('id_tipo').addEventListener('change', sincronizar);
    window.conectarEditorLineas(bloque.querySelector('[data-editor-lineas]'));
    filtrarMaquinas(bloque, false);
  }
  function numerar() {
    contenedor.querySelectorAll('.numero-maquina').forEach((titulo, i) => { titulo.textContent = 'Máquina ' + (i + 1); });
    boton.disabled = Number(total.value) >= maximo;
  }
  boton.addEventListener('click', function () {
    if (Number(total.value) >= maximo) return;
    const fragmento = document.createElement('div');
    fragmento.innerHTML = document.getElementById('plantilla-maquina').innerHTML.replace(/__prefix__/g, total.value);
    const bloque = fragmento.firstElementChild;
    contenedor.appendChild(bloque);
    total.value = Number(total.value) + 1;
    conectar(bloque);
    numerar();
    bloque.scrollIntoView({ behavior: 'smooth', block: 'start' });
  });
  form.addEventListener('input', actualizar);
  form.addEventListener('change', actualizar);
  form.addEventListener('lineas:cambio', actualizar);
  contenedor.querySelectorAll('.maquina').forEach(conectar);
  document.getElementById('cliente-nuevo').hidden = !!cliente.value;
  seleccionado.textContent = cliente.value ? 'Cliente seleccionado: ' + cliente.selectedOptions[0].text : '';
  numerar();
  actualizar();
})();
