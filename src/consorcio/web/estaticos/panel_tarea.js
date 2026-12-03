// Lista de tareas: "Chat con el proveedor" trae el panel con htmx (`/mantenimiento/tareas/<id>/panel`) y lo abre en el
// <dialog>. `?tarea=<id>` lo trae al cargar la página. Al cerrarlo se vacía: sin el div de la consulta, htmx deja de
// consultar esa tarea; también se va el motivo de una acción que no se pudo hacer.
document.addEventListener("htmx:afterSwap", (evento) => {
  if (evento.detail.target.id !== "panel-tarea-cuerpo") return;
  const panel = document.getElementById("panel-tarea");
  if (!panel.open) panel.showModal();
  const lista = document.getElementById("conversacion");
  if (lista) lista.scrollTop = lista.scrollHeight;
});
document.addEventListener("close", (evento) => {
  if (evento.target.id !== "panel-tarea") return;
  document.getElementById("panel-tarea-cuerpo").replaceChildren();
  document.getElementById("panel-tarea-aviso")?.remove();
}, true);
// Clic en el fondo, fuera del panel: lo cierra
document.addEventListener("click", (evento) => {
  if (evento.target.id === "panel-tarea") evento.target.close();
});
