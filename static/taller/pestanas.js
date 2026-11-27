(function () {
  const dashboard = document.querySelector(".rd");
  if (!dashboard) return;

  const kpis = dashboard.querySelector(".rd-kpis");
  const periodos = dashboard.querySelectorAll(".rd-chips a");
  const totalAlertas = Array.from(dashboard.querySelectorAll(".rd-alerta > b"))
    .reduce((total, contador) => total + Number(contador.textContent), 0);
  const secciones = [
    { id: "resumen", nombre: "Resumen", selector: ".rd-panels" },
    { id: "ordenes", nombre: "Últimas órdenes", selector: ".rd-recientes" },
    { id: "alertas", nombre: "Alertas", selector: ".rd-alertas" },
    { id: "rentabilidad", nombre: "Rentabilidad", selector: ".rd-detalle" },
  ].map((seccion) => ({ ...seccion, contenido: dashboard.querySelector(seccion.selector) }));
  if (!kpis || secciones.some(({ contenido }) => !contenido)) return;

  const barra = document.createElement("div");
  barra.className = "pt-barra no-print";
  barra.setAttribute("role", "tablist");
  barra.setAttribute("aria-label", "Secciones del resumen");
  kpis.after(barra);

  let anterior = barra;
  for (const seccion of secciones) {
    const boton = document.createElement("button");
    boton.type = "button";
    boton.className = "pt-boton";
    boton.id = "pt-" + seccion.id;
    boton.setAttribute("role", "tab");
    boton.textContent = seccion.nombre;
    if (seccion.id === "alertas" && totalAlertas > 0) {
      const contador = document.createElement("span");
      contador.className = "pt-badge";
      contador.textContent = totalAlertas;
      boton.append(" ", contador);
    }
    boton.addEventListener("click", () => mostrar(seccion.id, true));
    barra.append(boton);

    const panel = document.createElement("div");
    panel.setAttribute("role", "tabpanel");
    panel.setAttribute("aria-labelledby", boton.id);
    panel.tabIndex = 0;
    panel.append(seccion.contenido);
    anterior.after(panel);
    anterior = panel;
    seccion.boton = boton;
    seccion.panel = panel;
  }

  dashboard.querySelector(".rd-operacion").hidden = true;
  secciones[3].contenido.open = true;

  function mostrar(id, guardar = false) {
    const seleccionada = secciones.find((seccion) => seccion.id === id) || secciones[0];
    for (const seccion of secciones) {
      const activa = seccion === seleccionada;
      seccion.boton.setAttribute("aria-selected", String(activa));
      seccion.boton.tabIndex = activa ? 0 : -1;
      seccion.panel.hidden = !activa;
    }
    const hash = "#" + seleccionada.id;
    if (guardar) history.replaceState(history.state, "", hash);
    for (const enlace of periodos) enlace.hash = hash;
  }

  barra.addEventListener("keydown", (evento) => {
    const actual = secciones.findIndex(({ boton }) => boton === evento.target);
    if (actual < 0) return;
    let siguiente;
    switch (evento.key) {
      case "ArrowRight":
        siguiente = (actual + 1) % secciones.length;
        break;
      case "ArrowLeft":
        siguiente = (actual + secciones.length - 1) % secciones.length;
        break;
      case "Home":
        siguiente = 0;
        break;
      case "End":
        siguiente = secciones.length - 1;
        break;
      default:
        return;
    }
    evento.preventDefault();
    mostrar(secciones[siguiente].id, true);
    secciones[siguiente].boton.focus();
  });

  function mostrarDesdeUrl() {
    mostrar(location.hash.slice(1));
  }

  window.addEventListener("hashchange", mostrarDesdeUrl);
  mostrarDesdeUrl();
})();
