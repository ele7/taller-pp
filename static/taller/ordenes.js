(function () {
  const tabla = document.querySelector(".ot-admin-scroll table");
  if (!tabla) return;

  const filas = Array.from(tabla.querySelectorAll("[data-ot-fila]"));
  const exportacion = document.querySelector("[data-ot-exportacion]");
  const todos = exportacion.querySelector("[data-ot-todas]");
  const conteo = exportacion.querySelector("[data-ot-conteo]");
  const exportar = exportacion.querySelector("[data-ot-exportar]");

  function seleccionadas() {
    return filas.filter((casilla) => casilla.checked);
  }

  function actualizar() {
    const cantidad = seleccionadas().length;
    todos.checked = cantidad === filas.length;
    todos.indeterminate = cantidad > 0 && cantidad < filas.length;
    conteo.textContent = cantidad ? cantidad + " seleccionadas" : "";
    exportar.textContent = cantidad ? "Exportar selección CSV" : "Exportar página CSV";
  }

  todos.addEventListener("change", () => {
    for (const casilla of filas) casilla.checked = todos.checked;
    actualizar();
  });
  for (const casilla of filas) casilla.addEventListener("change", actualizar);
  window.addEventListener("pageshow", actualizar);
  actualizar();

  function celdaCsv(celda) {
    let texto = celda.textContent.replace(/\s+/g, " ").trim();
    if (/^[=+@-]/.test(texto) && !/^[+-](?:\$)?\d[\d.,]*(?: ?%)?$/.test(texto)) {
      texto = "'" + texto;
    }
    return '"' + texto.replace(/"/g, '""') + '"';
  }

  function lineaCsv(fila) {
    return Array.from(fila.cells).filter((celda) => !celda.classList.contains("no-print"))
      .map(celdaCsv).join(";");
  }

  exportar.addEventListener("click", () => {
    const eleccion = seleccionadas();
    const lineas = [lineaCsv(tabla.tHead.rows[0])];
    for (const casilla of eleccion.length ? eleccion : filas) {
      lineas.push(lineaCsv(casilla.closest("tr")));
    }
    const url = URL.createObjectURL(new Blob(["\uFEFF", lineas.join("\r\n")], { type: "text/csv;charset=utf-8" }));
    const enlace = document.createElement("a");
    enlace.href = url;
    enlace.download = "ordenes-de-trabajo.csv";
    enlace.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  });

  for (const celda of tabla.querySelectorAll(".ot-seleccion")) celda.hidden = false;
  exportacion.hidden = false;
})();
