# Infografías

Láminas para mostrar cómo funciona la POC y qué salió de los experimentos. Cada una es un HTML autocontenido
(solo carga fuentes de Google Fonts) y tiene al lado una captura PNG a 1920 px de ancho.

## Archivos

**Cómo se arma una respuesta (mensajería)**

| HTML | Captura | Qué es |
|---|---|---|
| [`infografia-poc-animada.html`](infografia-poc-animada.html) | [png](infografia-poc-animada.png) | Lámina única animada: del PDF a la respuesta citada. La captura es el estado final |
| [`infografia-poc-scroll.html`](infografia-poc-scroll.html) | [png](infografia-poc-scroll.png) | Lienzo largo en cinco pasos, se anima al bajar con el scroll |
| [`infografia-poc-fija.html`](infografia-poc-fija.html) | [png](infografia-poc-fija.png) | El mismo lienzo, sin animación y en fondo oscuro |

**Resultados de los experimentos**

| HTML | Captura | Qué es |
|---|---|---|
| [`infografia-resultados.html`](infografia-resultados.html) | [png](infografia-resultados.png) | Versión resumida, en barras: lectura de PDF, router, citas y redacción, y con qué nos quedamos |

## Cómo abrirlas

GitHub muestra el código del HTML, no la página. Para verla: descargar el archivo (botón *Download raw file*) y
abrirlo en el navegador, o usar un visor de HTML. Sin descargar nada, ver el PNG.

## Datos ilustrativos

- En las láminas de mensajería, las barras del cross-encoder (paso 4) tienen largos ilustrativos; las frases sí
  son reales.
- En resultados, los 21/39 y 19/39 de la POC integrada (consultas correctas en dev y test) salen de
  [`docs/informe.md`](../informe.md); no hay una corrida en el repo que los reproduzca.
