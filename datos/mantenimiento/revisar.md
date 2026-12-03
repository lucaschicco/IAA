# Revisión de las etiquetas

Para marcar una corrección: en la columna OK poné `sí` si está bien, o lo que tiene que decir (por ejemplo `etiqueta: ambigua`), y después cambialo en `casos.csv`.

Los de test son 31 y van marcados con **test**.

El contexto de cada caso (ahora, límite, horario, ocupados, duración y mensaje previo) está en `casos.csv`.

| id | tipo | partición | autor | mensaje | etiqueta | inicio esperado | paso esperado | OK |
|---|---|---|---|---|---|---|---|---|
| p01 | proveedor | dev | claude | dale, el jueves 10/12 a las 10 estoy ahi | acepta | 2026-12-10 10:00 | proponer_fecha | sí |
| p02 | proveedor | dev | claude | la del juevez me viene joya | acepta | 2026-12-10 15:00 | proponer_fecha | sí |
| p03 | proveedor | dev | claude | Perfecto 👍 nos vemos | acepta | 2026-12-14 11:30 | proponer_fecha | sí |
| p04 | proveedor | dev | claude | ok mie 16 a las 2 d la tarde, hay q avisarle a alguien o toco timbre? | acepta | 2026-12-16 14:00 | proponer_fecha | sí |
| p05 | proveedor | dev | claude | agendame la ultima q me ofreciste, gracias | acepta | 2027-01-13 16:30 | proponer_fecha | sí |
| p06 | proveedor | dev | claude | buenas, puedo el 16/12 15hs | propone | 2026-12-16 15:00 | proponer_fecha | sí |
| p07 | proveedor | dev | claude | esos dias ando a full, puede ser el sabado 12 a las 9 y media? | propone | 2026-12-12 09:30 | proponer_fecha | sí |
| p08 | proveedor | dev | claude | pasado mañana a las 14 puedo | propone | 2026-12-16 14:00 | proponer_fecha | sí |
| p09 | proveedor | dev | claude | a las 9 no llego, mismo dia pero 11.30 te va? | propone | 2026-12-21 11:30 | proponer_fecha | sí |
| p10 | proveedor | dev | claude | hola q tal, el martes 8 a las 10hs estaria yendo | propone | 2026-12-08 10:00 | repreguntar | sí |
| p11 | proveedor | dev | claude | mañana a las 20 despues del laburo puedo pasar | propone | 2026-12-10 20:00 | repreguntar | sí |
| p12 | proveedor | dev | claude | la semana que viene te confirmo, estoy complicado | ambigua |  | repreguntar | sí |
| p13 | proveedor | dev | claude | el jueves a la tarde puede ser | ambigua |  | repreguntar | sí |
| p14 | proveedor | dev | claude | mañana 9 y pico ando x ahi | ambigua |  | repreguntar | sí |
| p15 | proveedor | dev | claude | dale perfecto | ambigua |  | repreguntar | sí |
| p16 | proveedor | dev | claude | Hola! antes de pasarte un dia, cuantos matafuegos son? | pregunta |  | repreguntar | sí |
| p17 | proveedor | dev | claude | hay lugar para estacionar la camioneta o tengo q dejarla en la calle | pregunta |  | repreguntar | sí |
| p18 | proveedor | dev | claude | gracias pero ya no estamos haciendo tanques, busquen a otro | rechaza |  | escalar | sí |
| p19 | proveedor | dev | claude | mira la verdad no nos conviene ir hasta alla por un solo ascensor, lo dejamos pasar | rechaza |  | escalar | sí |
| p20 | proveedor | dev | claude | che mañana no llego, se me rompio la camioneta | cancela |  | reprogramar | sí |
| p21 | proveedor | dev | claude | tengo que cancelar lo del viernes, puede ser el lunes 21 a las 9? | cancela |  | reprogramar | sí |
| p22 | proveedor | **test** | claude | si si el martes 19 10.30 esta bien | acepta | 2027-01-19 10:30 | proponer_fecha | sí |
| p23 | proveedor | **test** | claude | me qda mejor el miercoles | acepta | 2027-01-20 15:00 | proponer_fecha | sí |
| p24 | proveedor | **test** | claude | barbaro, ahi vamos | acepta | 2027-01-22 16:00 | proponer_fecha | sí |
| p25 | proveedor | **test** | claude | el lunes a las 9 de la mañana podemos arrancar | propone | 2027-01-18 09:00 | proponer_fecha | sí |
| p26 | proveedor | **test** | claude | esos no puedo. el 21/1 al mediodia te sirve? | propone | 2027-01-21 12:00 | proponer_fecha | sí |
| p27 | proveedor | **test** | claude | recien tengo lugar el 26/1 a las 11hs | propone | 2027-01-26 11:00 | repreguntar | sí |
| p28 | proveedor | **test** | claude | pasado a las 3 de la tarde | propone | 2027-01-20 15:00 | repreguntar | sí |
| p29 | proveedor | **test** | claude | uh ese dia no puedo | ambigua |  | repreguntar | sí |
| p30 | proveedor | **test** | claude | puede ser jueves o viernes, avisame q les queda mejor | ambigua |  | repreguntar | sí |
| p31 | proveedor | **test** | claude | es todo el edificio o solo los palieres? asi calculo cuanto llevo | pregunta |  | repreguntar | sí |
| p32 | proveedor | **test** | claude | a quien le facturo, al consorcio o a la administracion | pregunta |  | repreguntar | sí |
| p33 | proveedor | **test** | claude | Disculpa pero esa zona no la cubrimos mas | rechaza |  | escalar | sí |
| p34 | proveedor | **test** | claude | por ese precio no me rinde, prefiero no agarrarlo. saludos | rechaza |  | escalar | sí |
| p35 | proveedor | **test** | claude | perdon, no voy a poder ir el miercoles, tengo al chico enfermo | cancela |  | reprogramar | sí |
| p36 | proveedor | **test** | claude | surgio una urgencia en otro edificio, corramos lo del viernes para la otra semana | cancela |  | reprogramar | sí |
| p37 | proveedor | **test** | daniela | che, se me complicó un trabajo que estoy haciendo no llego. | cancela |  | reprogramar | sí |
| p38 | proveedor | **test** | daniela | La última vez estuvimos mucho tiempo para cobrar, no me conviene trabajar así | rechaza |  | escalar | sí |
| p39 | proveedor | **test** | daniela | para esa semana imposible. Te puedo ofrecer la semana después de las fiestas | ambigua |  | repreguntar | sí |
| p40 | proveedor | **test** | daniela | complicadisima esa semana. La siguiente se sirve? | ambigua |  | repreguntar | sí |
| p41 | proveedor | **test** | daniela | no me avisaron la última vez que fui que iban a seguir con nosotros. No lo tenía agendado. Recien tengo agenda para la semana del 10/01 | ambigua |  | repreguntar | sí |
| c01 | cierre | dev | claude | Vino el técnico a las 10, hizo el service completo y dejó la oblea. Todo ok | realizada |  | cerrar | sí |
| c02 | cierre | dev | claude | llegaron 40 min tarde pero lo hicieron, quedo todo funcionando | realizada |  | cerrar | sí |
| c03 | cierre | dev | claude | listo lo de los tanques, limpiaron los dos y dejaron el certificado | realizada |  | cerrar | sí |
| c04 | cierre | dev | claude | Al final recargaron los 12 matafuegos sin problema, no quedo nada pendiente | realizada |  | cerrar | sí |
| c05 | cierre | dev | claude | lo esperamos toda la mañana y no aparecio nadie, ni avisó | no_vino |  | reprogramar | sí |
| c06 | cierre | dev | claude | me mando un msj a ultima hora q no llegaba, asi q nada | no_vino |  | reprogramar | sí |
| c07 | cierre | dev | claude | vino pero no habia nadie pa abrirle y se fue | no_pudo_entrar |  | escalar | sí |
| c08 | cierre | dev | claude | El de la desinfeccion llego a horario, pero la llave de la terraza no andaba y no pudo pasar | no_pudo_entrar |  | escalar | sí |
| c09 | cierre | dev | claude | hicieron uno solo de los dos tanques, el otro lo dejaron para la prox | parcial |  | escalar | sí |
| c10 | cierre | dev | claude | arranco con el ascensor 1 pero se quedo sin repuestos y el 2 ni lo toco | parcial |  | escalar | sí |
| c11 | cierre | dev | claude | vino, cambió la bomba pero dice que hay que volver por el flotante | requiere_seguimiento |  | escalar | sí |
| c12 | cierre | dev | claude | service hecho, pero avisan q el cable de traccion esta gastado y conviene presupuestar el cambio | requiere_seguimiento |  | escalar | sí |
| c13 | cierre | **test** | claude | Todo perfecto, desinfectaron palieres y sotano y pasaron el remito | realizada |  | cerrar | sí |
| c14 | cierre | **test** | claude | se complico un poco xq el ascensor estaba trabado pero al final lo dejaron andando | realizada |  | cerrar | sí |
| c15 | cierre | **test** | claude | ni noticias del de los matafuegos, quedó en venir a las 11 y son las 4 | no_vino |  | reprogramar | sí |
| c16 | cierre | **test** | claude | hoy tampoco vinieron, es la segunda vez | no_vino |  | reprogramar | sí |
| c17 | cierre | **test** | claude | tocaron timbre varias veces y como no les contestó nadie se volvieron | no_pudo_entrar |  | escalar | sí |
| c18 | cierre | **test** | claude | Llegaron a hacer los pisos 1 al 4 nomas, se les hizo tarde | parcial |  | escalar | sí |
| c19 | cierre | **test** | claude | el tanque quedo limpio pero la tapa esta rajada, hay q reemplazarla antes del verano | requiere_seguimiento |  | escalar | sí |
| c20 | cierre | **test** | claude | Hicieron el control y esta todo en regla, salvo 3 matafuegos q vencen en marzo y hay que agendarlos | requiere_seguimiento |  | escalar | sí |
| c21 | cierre | **test** | daniela | Se desinfecto el tanque pero a la bomba le cuesta arrancar, va a haber que hacer algo porque está fallando | requiere_seguimiento |  | escalar | sí |
| c22 | cierre | **test** | daniela | dice que pasaron fuera de mi horario y no había nadie para abrirle. No me avisaron y se fueron | no_pudo_entrar |  | escalar | sí |
| c23 | cierre | **test** | daniela | Pasaron por todos los pisos, muchos no le abrieron, como siempre. | realizada |  | cerrar | sí |
