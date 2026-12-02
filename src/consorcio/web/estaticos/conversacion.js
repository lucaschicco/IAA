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

function burbuja(clase, texto) {
  const div = document.createElement("div");
  div.className = `conv-mensaje conv-${clase}`;
  const p = document.createElement("p");
  p.className = "texto";
  p.textContent = texto;
  div.append(p);
  return div;
}
