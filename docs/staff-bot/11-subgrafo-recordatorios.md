# Subgrafo: recordatorios (borrador, 26-sep-2026)

Solicitud 10 (poner, ver, cambiar, posponer y quitar recordatorios, con o sin venta). Diagrama y tablas:
artefacto "Subgrafo recordatorios". Las decisiones marcadas como propuesta las resolvió Claude por
delegación de Edgar; se pueden revertir.

## Estructura
- **Crear o cambiar:** `interpretar_recordatorio` (modelo), `resolver_cuando` (código), `buscar_venta`,
  `confirmar_antes_de_escribir` (pieza compartida), `guardar_recordatorio`.
- **Ver, quitar, posponer, hecho:** `listar_recordatorios`, `identificar_recordatorio`, `aplicar_cambio`,
  `quitar_recordatorio`, `marcar_hecho` y una pausa con opciones a un toque para posponer.
- Un solo nodo de modelo. **El envío no está aquí:** lo hace el reloj (solicitud 14, nodo `avisar`).

## Dependencia de las plantillas de WhatsApp
Este subgrafo solo guarda filas y no depende de las plantillas. El **envío** sí: cuando pasan más de 24 horas
desde el último mensaje de la persona, WhatsApp solo deja mandar con una plantilla aprobada por Meta. Hace
falta una plantilla de recordatorio (el texto como variable, botones "Hecho" y "Posponer"). Se decide al
diseñar `avisar`.

**Costo, verificado en la página oficial de Meta (developers.facebook.com/docs/whatsapp/pricing, 26-sep-2026):**
los mensajes que no son plantilla y las plantillas de utilidad dentro de una ventana de servicio abierta son
gratis. Un blog de terceros (Sleekflow) decía que dejaban de serlo el 1 de octubre de 2026; la página oficial
no lo dice, y sus cambios de esa fecha son de otros países, no de México. La tabla de
`memory/project_v1_costs.md` no cambia. Una plantilla fuera de la ventana sí se cobra; la tarifa en pesos está
en el archivo de tarifas de Meta, que no revisé.

## Decisiones (propuesta)
1. **La fecha se calcula dos veces y se comparan.** El modelo devuelve el "cuándo" tal como se dijo y una
   fecha propuesta; el código la calcula aparte con una biblioteca de fechas (`dateparser`, con zona
   America/Mexico_City). Si no coinciden, ya pasó o es ambigua ("el 20"), se pregunta. Es criterio propio,
   apoyado en el principio de reglas en código antes que en el modelo; la biblioteca y su manejo de zonas
   horarias están en su documentación oficial. Hay que validarlo con un conjunto de expresiones reales en
   español antes de fiarse.
2. **Se guarda en UTC más la zona horaria de México por nombre**, no una diferencia fija. Apoyo: guías de
   terceros sobre programadores y horario de verano. Que México ya no cambia de horario es conocimiento mío,
   no verificado aquí.
3. **Envío al menos una vez, con clave única:** el reloj reclama la fila con `FOR UPDATE SKIP LOCKED`, manda,
   y marca enviado con una restricción única; un rescatador libera las filas reclamadas que quedaron
   colgadas. Es la cola con reclamo atómico que ya existe (documento 05). Apoyo: guías de terceros de colas
   en Postgres.
4. **Un recordatorio atrasado sí se envía.** Las guías dicen que un programador caído no debe repetir sesenta
   ejecuciones perdidas de un trabajo periódico; un recordatorio pedido por una persona es de una sola vez y
   no se pierde. Al volver, se envía en la siguiente hora permitida y dice que va con retraso.
5. **Hora nocturna:** si alguien pide "a las 11 pm", el bot lo dice en la confirmación ("te aviso a las 8:00
   am, no aviso de noche") para que no sorprenda (regla 7).
6. **Cambiar, posponer y quitar se aplican y se dicen**, sin pausa de confirmación (son propios y reversibles);
   crear siempre confirma (regla 1). Al cancelar una venta se apagan sus recordatorios (documento 08).

## Reglas de la solicitud 10 que aplica
1 confirma cómo entendió el cuándo; 2 hora por defecto 9:00 am de México; 3 si la fecha ya pasó o es ambigua,
pregunta; 4 con venta, el aviso la incluye; 5 solo para quien lo pide; 6 ver, cambiar y quitar por WhatsApp;
7 nunca avisa entre las 10 pm y las 7 am, espera hasta las 8 am; 8 botones "Hecho" y "Posponer".

## De dónde sale cada decisión
Documentación oficial: la biblioteca `dateparser` (relativos, zona horaria); las pausas dentro de subgrafos y
la confirmación ya verificadas en los documentos 05 y 10. Documentación oficial de Meta: precios de mensajes. Guías de terceros: zona horaria y programadores,
colas en Postgres, plantillas de WhatsApp. Criterio propio: el doble cálculo de la fecha, enviar los
atrasados, y qué se confirma y qué no.

**No verificado:** la tarifa en pesos de una plantilla fuera de la ventana; que el doble cálculo de la fecha acierte
en un conjunto real de expresiones en español.
