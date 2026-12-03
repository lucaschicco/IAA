// Conversación de mantenimiento (portal del proveedor y detalle de la tarea): manda el mensaje sin recargar la página.
// Sin este archivo el formulario funciona igual, con POST y redirección. El servidor contesta con un fragmento HTML
// (los mensajes nuevos, o el aviso si no se pudo) cuando el pedido trae la cabecera X-Fragmento; si la respuesta no es
// un fragmento (un error inesperado), el formulario se manda como siempre.
document.addEventListener("submit", async (evento) => {
  const form = evento.target;
  if (!form.matches("form[data-conversacion]")) return;
  const campo = form.querySelector("textarea");
  if (!campo.value.trim()) return;
  evento.preventDefault();
  const lista = document.getElementById(form.dataset.conversacion);
  const aviso = form.parentElement.querySelector(".conv-aviso");
  const boton = form.querySelector("button[type=submit]");
  const datos = new FormData(form);
  const desde = lista.querySelectorAll(".conv-mensaje").length;
  const propio = burbuja(form.dataset.clase, campo.value.trim());
  const espera = burbuja("asistente conv-esperando", form.dataset.espera);
  lista.append(propio, espera);
  lista.scrollTop = lista.scrollHeight;
  boton.disabled = true;
  try {
    const respuesta = await fetch(form.action, {method: "POST", body: datos, headers: {"X-Fragmento": String(desde)}});
    if (!respuesta.headers.get("X-Fragmento")) {
      form.submit();
      return;
    }
    const html = await respuesta.text();
    propio.remove();
    espera.remove();
    if (respuesta.ok) {
      lista.querySelector(".conv-vacio")?.remove();
      lista.insertAdjacentHTML("beforeend", html);
      campo.value = "";
      aviso.replaceChildren();
    } else {
      aviso.innerHTML = html;
    }
  } catch {
    propio.remove();
    espera.remove();
    aviso.textContent = "No se pudo enviar. Probá de nuevo.";
  } finally {
    boton.disabled = false;
    lista.scrollTop = lista.scrollHeight;
  }
});

// "Llamar al proveedor" (detalle de la tarea): mientras se crea la llamada, el botón se desactiva y dice "Llamando…".
// El formulario se manda igual que sin este archivo.
document.addEventListener("submit", (evento) => {
  const form = evento.target;
  if (!form.matches("form[data-llamando]")) return;
  const boton = form.querySelector("button[type=submit]");
  boton.disabled = true;
  boton.textContent = form.dataset.llamando;
});

// El detalle de la tarea se actualiza solo (htmx, `_tarea_partes.html`). La conversación nueva queda donde se estaba
// leyendo, o abajo de todo si se estaba abajo. Mientras se manda un mensaje no se reemplaza: llega en la consulta siguiente.
let lectura = null;
document.addEventListener("htmx:beforeSwap", (evento) => {
  const lista = document.getElementById("conversacion");
  if (evento.detail.target.id !== "tarea-vivo" || !lista) return;
  if (lista.querySelector(".conv-esperando")) {
    evento.detail.shouldSwap = false;
    return;
  }
  lectura = {abajo: lista.scrollHeight - lista.scrollTop - lista.clientHeight < 40, desde: lista.scrollTop};
});
document.addEventListener("htmx:afterSwap", () => {
  const lista = document.getElementById("conversacion");
  if (!lectura || !lista) return;
  lista.scrollTop = lectura.abajo ? lista.scrollHeight : lectura.desde;
  lectura = null;
});

function burbuja(clase, texto) {
  const div = document.createElement("div");
  div.className = `conv-mensaje conv-${clase}`;
  const p = document.createElement("p");
  p.className = "texto";
  p.textContent = texto;
  div.append(p);
  return div;
}
