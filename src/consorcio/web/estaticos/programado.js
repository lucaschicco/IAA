// Mantenimiento programado: al elegir el equipo, los proveedores de su rubro pasan primero en la lista. Sin este archivo
// el formulario funciona igual, con el orden que armó el servidor (el del equipo guardado, si hay).
document.addEventListener("change", (evento) => {
  const equipo = evento.target;
  if (!equipo.matches("select[name=equipo]")) return;
  const rubro = equipo.selectedOptions[0]?.dataset.rubro;
  const lista = equipo.form.querySelector("select[name=proveedor_id]");
  const opciones = [...lista.querySelectorAll("option[data-rubro]")];
  opciones.sort((a, b) => (b.dataset.rubro === rubro) - (a.dataset.rubro === rubro) || a.text.localeCompare(b.text, "es"));
  lista.append(...opciones);  // mover las opciones no cambia cuál está elegida
});
