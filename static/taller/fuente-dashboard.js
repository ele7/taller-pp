(function () {
  const selector = document.querySelector("#rd-fuente");
  if (!selector) return;

  const clave = "taller.fuente-dashboard";
  const fuentes = new Set(Array.from(selector.options, (opcion) => opcion.value));
  const cargadas = new Set(["Inter"]);

  function aplicar(fuente) {
    if (!fuentes.has(fuente)) return;
    if (!cargadas.has(fuente)) {
      const hoja = document.createElement("link");
      hoja.rel = "stylesheet";
      hoja.href = "https://fonts.googleapis.com/css2?family="
        + encodeURIComponent(fuente).replace(/%20/g, "+")
        + ":wght@400;500;600;700;800&display=swap";
      document.head.append(hoja);
      cargadas.add(fuente);
    }
    document.body.style.setProperty("--rd-fuente", '"' + fuente + '"');
    selector.value = fuente;
  }

  try {
    aplicar(localStorage.getItem(clave));
  } catch {
    // El selector sigue funcionando si el navegador bloquea el almacenamiento.
  }
  selector.addEventListener("change", () => {
    aplicar(selector.value);
    try {
      localStorage.setItem(clave, selector.value);
    } catch {
      // La fuente se mantiene durante la visita.
    }
  });
  selector.parentElement.hidden = false;
})();
