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

**Costo de WhatsApp (26-sep-2026). Oficial, según la página de precios de Meta
(developers.facebook.com/documentation/business-messaging/whatsapp/pricing):** los mensajes que no son
plantilla y las plantillas de utilidad dentro de una ventana de servicio abierta son gratis; una plantilla
fuera de la ventana se cobra. La tarifa vigente es la del 1 de julio de 2026, y solo viene en archivos
descargables (uno por moneda), que no abrí. La misma página dice que Meta anunciaría las tarifas del 1 de
octubre de 2026 a más tardar el 1 de septiembre, y la parte que pude leer no dice que México cambie.
**De terceros, no oficial:** blogs (FormBeep, go4whatsup, EngageLab) dan 0.0080 USD por plantilla de utilidad
en México y, algunos, que desde el 1 de octubre de 2026 las respuestas dentro de la ventana dejan de ser
gratis. Esto último contradice la página oficial tal como la pude leer y **queda sin resolver**: no encontré
la página oficial de "cambios de precios", que devolvió solo el menú del sitio. Antes de fijar costos hay que
abrir el archivo de tarifas de MXN y esa página. Orden de magnitud, con la cifra de terceros: mil plantillas
al mes serían unos 8 USD.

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

## Reloj: qué dice LangGraph
Documentación oficial (docs.langchain.com/langsmith/cron-jobs): los cron jobs de LangGraph son una función del
servicio de LangSmith Deployment, con dos modos (un hilo nuevo por disparo, o un hilo existente). No hay un
patrón oficial de recordatorios para la librería sola. Con la librería sola, el reloj es nuestro: filas de
recordatorios en Postgres y un proceso que las reclama (decisión 3). Esto coincide con el documento 05, secciones
5 y 7.

## Reglas de la solicitud 10 que aplica
1 confirma cómo entendió el cuándo; 2 hora por defecto 9:00 am de México; 3 si la fecha ya pasó o es ambigua,
pregunta; 4 con venta, el aviso la incluye; 5 solo para quien lo pide; 6 ver, cambiar y quitar por WhatsApp;
7 nunca avisa entre las 10 pm y las 7 am, espera hasta las 8 am; 8 botones "Hecho" y "Posponer".

## De dónde sale cada decisión
Documentación oficial: la biblioteca `dateparser` (relativos, zona horaria); las pausas dentro de subgrafos y
la confirmación ya verificadas en los documentos 05 y 10. Documentación oficial de Meta: precios de mensajes. Guías de terceros: zona horaria y programadores,
colas en Postgres, plantillas de WhatsApp. Criterio propio: el doble cálculo de la fecha, enviar los
atrasados, y qué se confirma y qué no.

**No verificado:** la tarifa en pesos (solo tengo la de USD, de terceros) y si el 1 de octubre cambia el cobro dentro de la ventana; que el doble cálculo de la fecha acierte
en un conjunto real de expresiones en español.
