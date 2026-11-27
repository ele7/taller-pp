# Órdenes de trabajo del taller

Reemplaza la planilla de OT: recepción e itemizado por máquina desde el celular,
con total e IVA calculados, nunca escritos a mano. La numeración
continúa desde la planilla (la primera OT que crea el sistema es la **764**).

## Puesta en marcha

```powershell
# Dependencias (el entorno .venv ya está creado)
.\.venv\Scripts\python.exe -m pip install -r requirements.txt

# Base de datos y catálogos
.\.venv\Scripts\python.exe manage.py migrate
.\.venv\Scripts\python.exe manage.py cargar_catalogos   # marcas y servicios frecuentes

# Un usuario para entrar (pide clave en pantalla)
.\.venv\Scripts\python.exe manage.py createsuperuser

# CSS de la sección Catálogos (requiere Node)
npm install
npm run build

# Servidor
.\.venv\Scripts\python.exe manage.py runserver
```

Luego: <http://127.0.0.1:8000/>

El `npm run build` solo hace falta para **Catálogos**: el resto de la aplicación
usa CSS escrito a mano que no se compila. Si se omite, las páginas de Catálogos
se ven sin estilos; nada más se rompe. Mientras se trabaja en esa sección,
`npm run css:watch` recompila al guardar.

### Desde el celular, en la red del taller

```powershell
.\.venv\Scripts\python.exe manage.py runserver 0.0.0.0:8000
```

Y en el teléfono se abre `http://<IP-del-PC>:8000/` (la IP sale con `ipconfig`).
Conviene agregar el formulario de recepción a la pantalla de inicio del teléfono.

## Cómo se usa

La navegación son cuatro pestañas (abajo en el celular, arriba en el PC):
**Órdenes · Nueva OT · Clientes · Catálogos**.

| Pantalla | Para qué |
|---|---|
| `/` | Lista de OT, buscador por número, cliente o n° de serie, filtro por estado con conteos |
| `/recepcion/` | Nueva OT: cliente + 1 a 10 máquinas + repuestos, mano de obra y pack opcional por máquina; totales en vivo |
| `/ot/<número>/` | Detalle, totales, cambio de estado, WhatsApp al cliente, imprimir |
| `/item/<id>/valorizar/` | Líneas de una máquina de la OT + aplicar un pack de mantención |
| `/clientes/` | Mantenedor: alta, edición, borrado, buscador; ficha con máquinas y OT |
| `/maestros/` | Packs de mantención, servicios con precio sugerido, marcas |
| `/m/<código>/` | Ficha e historial de una máquina — es el destino del QR |
| `/admin/` | Usuarios, folios y edición cruda de cualquier dato |

### Packs de mantención

Un pack es el conjunto de líneas que lleva una mantención típica (bujía, filtro,
nylon, mano de obra). Se arma en **Maestros → Packs**, con un alcance: tipo de
máquina y, si hace falta, marca. Al valorizar una máquina, el sistema ofrece solo
los packs que le sirven, del más específico al más genérico.

Al aplicarlo, las líneas **se copian** con su precio. Cambiar el pack después no
mueve ninguna OT ya tomada. Si una línea del pack no trae precio propio y apunta
a un servicio del catálogo, se usa el precio sugerido de ese servicio al momento
de aplicar; si no hay ninguno, la línea queda *por definir*.

## Decisiones que conviene saber

- **Numeración por folio.** Una tabla `Folio` guarda el último número y se bloquea
  al pedir el siguiente. `Max(numero) + 1` no servía: no se puede bloquear un
  agregado y reutilizaba números al borrar la última OT.
- **Líneas sin precio.** `valor_unitario` nulo significa "por definir": suma 0 y la
  OT queda marcada con `tiene_pendientes`, así que el total aparece como piso, no
  como precio final. La vista y el admin lo advierten en amarillo.
- **IVA.** Se ingresan únicamente valores netos y el 19% se suma al final.
  El redondeo es por línea para que el total cuadre con lo impreso.
- **Descuento.** Es neto y se aplica antes del IVA. No puede superar la suma de
  las líneas; se valida también al editarlas o eliminarlas.
- **Abono.** Puede registrarse al recibir una máquina sin valorizar. Al completar
  los precios se exige que no supere el total.
- **Confección de presupuesto.** No se registra ni cobra en el sistema.
- **RUT.** Se normaliza a `12345678-K` y es único cuando se llena (los clientes sin
  RUT no chocan entre sí).
- **Marcas** se guardan en mayúsculas desde un catálogo, para no terminar con
  `STILH` y `STIHL` conviviendo.
- **Todo pide login.** El formulario escribe en la base y queda expuesto en la red
  del taller; el login es el del admin de Django.
- **Interfaz plana, siempre clara.** Sin sombras ni degradados, iconos SVG, fondo
  claro fijo (`color-scheme: light`): el modo oscuro del teléfono dejaba la
  pantalla ilegible en el taller. Tipografía del sistema a propósito, para no
  depender de internet. Objetivos táctiles de 44px e inputs de 16px (evita el
  zoom de iOS). El CSS está en `static/taller/estilo.css`.

## Presupuestos y comprobantes

En el detalle de una OT, **Preparar documento** permite elegir presupuesto o
comprobante de trabajo/entrega. Primero se muestra un borrador HTML. La emisión
final requiere al menos una máquina, líneas por máquina, todos los precios y
los datos del taller. Los precios son netos; se aplica el descuento antes del IVA.
El abono es el acumulado de la OT, sin un historial de pagos individuales.

Configurar en el entorno del proceso Django:

```text
TALLER_NOMBRE=
TALLER_RUT=
TALLER_DIRECCION=
TALLER_TELEFONO=
TALLER_CORREO=
```

No se incluyen datos de ejemplo como valores por defecto. El correo es opcional.
Crear un archivo `.env` por sí solo no carga estas variables: el servicio del VPS
o la terminal que inicia Django deben proporcionarlas.

**Packs.** Al aplicar un pack se conserva una copia de su nombre, código,
descripción y cantidad, junto con sus componentes valorizados. Las cantidades de
los componentes se multiplican por la cantidad de packs. El subtotal del pack
resume sus componentes; no se suma como un cargo adicional. Los valores sugeridos
del catálogo no modifican las líneas ya copiadas. Cambiar o eliminar el maestro
no modifica el pack aplicado. Las líneas antiguas conservan su información, sin
inventar su procedencia ni atribuirlas retrospectivamente a un pack.

**Inventario.** Stock, compra por encargo y por definir son indicaciones de
procedencia. No verifican existencias, reservan ni descuentan inventario.

**Versiones.** Cada emisión guarda una copia de los datos y los bytes originales
del PDF en `DocumentoOT`. La descarga siempre devuelve ese archivo, incluso si
cambia la OT, el cliente, la máquina o la configuración del taller. Un reenvío
del mismo formulario no emite una segunda versión. Emitir no cambia el estado
de la OT ni envía mensajes. Los documentos tienen acceso autenticado y no se
publican en una carpeta de medios. Debe incluirse la base en los respaldos.

La migración `0004` agrega campos opcionales, `PackAplicado` y `DocumentoOT`.
La `0005` agrega costos y su confirmación. Ambas son aditivas y se aplicaron
localmente con autorización y respaldo. Para otro entorno, respaldar su base
antes de ejecutar `python manage.py migrate`.

**WeasyPrint.** `pip install -r requirements.txt` instala el paquete Python.
Las dependencias nativas dependen del sistema. Consultar las
[instrucciones oficiales](https://doc.courtbouillon.org/weasyprint/stable/first_steps.html).
En Debian/Ubuntu, instalar Pango y las bibliotecas indicadas para la versión del
sistema. En Windows, configurar `WEASYPRINT_DLL_DIRECTORIES` apuntando al directorio
que contiene las DLL de Pango. En este entorno se descargó el runtime oficial
70.0 bajo `.venv/weasyprint-runtime`; se puede usar desde PowerShell:

```powershell
$env:WEASYPRINT_DLL_DIRECTORIES = "$PWD\.venv\weasyprint-runtime\onedir\weasyprint\_internal"
.\.venv\Scripts\python.exe -m weasyprint --info
.\.venv\Scripts\python.exe manage.py runserver
```

El runtime está dentro del entorno virtual, no forma parte del código ni modifica
la configuración global de Windows. Si el motor no puede iniciarse, la interfaz
muestra el error sin guardar un documento incompleto.

## Costos y rentabilidad

En **Nueva OT** se puede ingresar el itemizado antes de guardar. Cada máquina
tiene repuestos y servicios separados, catálogo de servicios y un pack opcional
con vista previa de sus componentes. El pack se copia al guardar; su desglose
queda asociado a esa máquina. Los subtotales, IVA, descuento neto, abono y saldo
se muestran en vivo y se recalculan en el servidor. Se puede recibir una máquina
sin detalle o con precios por definir y completarla después en **Valorizar**.
Si hay errores, se conservan los campos y no se guarda una OT parcial.

El listado tiene vistas **Operativa** y **Rentabilidad** sobre las mismas OT.
El selector conserva búsqueda y filtros; no copia registros ni guarda totales.
En **Costos**, elegir la máquina y registrar el costo neto unitario real de cada
línea. Los consumos no cobrados como líneas van en **Costos adicionales** y no
deben duplicar costos ya registrados. Es posible dejar costos pendientes y
continuar después, sin confirmar que estén completos.

- **Venta neta:** suma del itemizado de todas las máquinas, menos descuento neto.
  Los componentes de packs se cuentan una sola vez.
- **Costo:** cantidades por costo neto unitario, más costos adicionales. Se
  redondea cada subtotal al peso con la misma regla de las ventas.
- **Utilidad bruta:** venta neta menos costo. Solo contempla costos registrados.
- **Margen:** utilidad dividida por venta neta, por cien. Con venta cero se muestra
  «No aplica». IVA y abonos no modifican la utilidad.
- Sin costos completos y confirmados para todas las máquinas se muestra
  **Costo pendiente**, sin utilidad ni margen. Vacío es desconocido; cero solo
  es válido si se ingresa expresamente. Una máquina sin líneas también deja
  la venta pendiente. Los presupuestos se identifican como rentabilidad prevista.

Stock y encargo usan costos reales registrados para esa OT; no se toma el precio
de venta como costo, ni el precio actual de catálogo como costo histórico. Esta
etapa no incorpora un libro de inventario ni una importación de compras.

Editar, agregar o eliminar líneas o costos desde la aplicación invalida la
confirmación de esa máquina. Aplicar otro pack también la invalida. Los costos
se guardan en una pantalla interna y no se agregan a los PDFs del cliente ni a
las versiones ya emitidas. Los datos anteriores a la migración quedan pendientes,
sin modificar sus precios ni sus cantidades.

## La sección Catálogos usa Tailwind + FlyonUI

Catálogos se rehízo con [FlyonUI](https://flyonui.com) (componentes sobre
Tailwind v4) y es la **única** sección que no usa el CSS propio. Vive aislada a
propósito:

- Sus plantillas extienden `taller/base_catalogos.html`, que carga
  únicamente `static/taller/catalogos-ui.css` — no `estilo.css`, `interfaz.css`,
  `panel.css` ni `taller-movil.css`.
- El motivo es un choque de nombres real: `estilo.css` define `.btn` y
  `panel.css` define `.menu`, y FlyonUI define las dos. Además el *preflight* de
  Tailwind le pisaría los estilos base al encabezado que comparten las demás
  pantallas.
- La contrapartida es que la navegación existe en dos sistemas y se nota una
  costura visual al entrar y salir de Catálogos. Es intencional hasta decidir si
  se migra el resto.

El código fuente del CSS es `assets/catalogos.css` y se compila a
`static/taller/catalogos-ui.css`, que **no se versiona**: se regenera con
`npm run css`. Los iconos son Tabler vía Iconify (`icon-[tabler--lapiz]`), no el
sprite SVG de `_iconos.html`.

Los formularios de Catálogos usan sus propios gemelos
(`catalogos/form_simple.html` y `catalogos/_campo.html`) porque los originales
de `comunes/` y `parciales/` los comparte la sección Clientes. `_form_simple()`
recibe qué plantilla usar. Los widgets los sigue renderizando Django sin clases:
se estilan por selector de elemento dentro de `.form-catalogo`, así que no hubo
que tocar `forms.py`.

**Cuidado con los comentarios de plantilla.** `{# … #}` en Django funciona solo
en una línea: su lexer no cruza saltos de línea. Un `{# … #}` multilínea se
filtra como texto al HTML y los tags que queden dentro **se ejecutan** — un
`{% include %}` de ejemplo dentro de un comentario hizo que `_campo.html` se
incluyera a sí misma hasta agotar la pila. Para varias líneas va
`{% comment %}…{% endcomment %}`.

## Ejecutar las pruebas

```powershell
.\.venv\Scripts\python.exe manage.py test taller
```

## Pendientes conocidos

- **El formulario de packs sigue con el diseño viejo.** `catalogos/pack_form.html`
  es la única pantalla de Catálogos que todavía extiende `taller/base.html`:
  incluye `parciales/_lineas_editor.html`, que comparte markup y `lineas.js` con
  Recepción y Valorizar. Migrarlo exige portar ese editor, y dejarlo a medias
  significaría mostrarlo sin estilos. Se nota al entrar desde la lista de packs.

- El QR se imprime aparte: la ficha vive en `/m/<código>/`, pero todavía no se
  genera la imagen (sería `pip install qrcode` y una vista que devuelva el PNG).
- La factura o boleta sigue emitiéndose fuera del sistema; los documentos de OT son internos.
- SQLite alcanza de sobra para un taller; si algún día hay varios puestos
  escribiendo fuerte, mover a PostgreSQL es cambiar `DATABASES`.
