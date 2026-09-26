# Staff bot: lo que hace

Paso 2 del rediseño. Lista en lenguaje llano de lo que el vendedor le pide al bot y de lo que
el bot hace por su cuenta. Se acordó con Edgar; los detalles de cada punto se van llenando.

## Lo que el vendedor le pide al bot

1. **Registrar una cotización.** Manda un PDF, una captura, una liga o un chat de algo que todavía
   no se vende. Casi no exige datos (cliente, destino, quizá precio); lo que importa es el seguimiento.
2. **Registrar una venta.** Lo mismo pero ya vendido. Exige precio, comisión y fecha límite de
   pago, porque hay dinero y un plazo del mayorista.
3. **Convertir una cotización en venta.** "Javier aceptó."
4. **Consultar.** "¿A qué hora sale Javier?", "¿cuánto llevo de comisión?", "¿qué pagos vencen?"
   Incluye consultas en agregado (comisiones, pagos por vencer, viajes próximos), también por WhatsApp.
5. **Cambiar un dato** de una venta o cotización. "Pon la salida el día 20."
6. **Cancelar una venta**, con motivo.
7. **Guardar un archivo en una venta.** Itinerario, voucher, liga.
8. **Pedir un archivo de vuelta.** "Mándame el itinerario de Javier."
9. **Apuntar un pago.** "Javier abonó 5 mil."
10. **Poner un recordatorio**, con o sin venta. "Recuérdame el viernes cobrarle a Javier" (con venta)
    o "recuérdame llamar al mayorista mañana" (suelto).
11. **Directorio de proveedores.** Agregar, consultar, cambiar y borrar un proveedor.
    Cada proveedor tiene nombre y varias personas de contacto; cada persona tiene nombre y, según el caso,
    teléfono, correo o ambos (no siempre los dos). Notas queda para después.
    La carga inicial la entrega Edgar y se hace una sola vez.
12. **Preguntas generales del sector y consejos de venta.** Las contesta el modelo con su conocimiento
    general, sin base de conocimiento propia por ahora. Límite: lo legal, lo fiscal y lo específico de un
    proveedor no se contesta de memoria (se dice que no se sabe o que hay que consultarlo).

## Lo que el bot hace por su cuenta

13. **Preguntar** cuando le falta algo y entender la respuesta corta ("Duarte", "sí").
14. **Avisar** de pagos por vencer, fechas límite del mayorista y viajes próximos.

## Decisiones tomadas

- Registrar una cotización y registrar una venta son solicitudes distintas.
- Borrar documentos **no** entra por WhatsApp (solo en el panel): es irreversible y el bot ya
  interpretó mal frases sueltas varias veces.
- Borrar un proveedor **sí** entra por WhatsApp. Las ventas que ya lo mencionan conservan el nombre
  del proveedor y el de su persona de contacto, aunque el proveedor ya no esté en el directorio.
- Los avisos automáticos y los recordatorios entran al alcance; ambos obligan al bot a escribir
  sin que le hayan mandado nada.

- Al convertir una cotización en venta es **el mismo registro** que cambia de tipo. Conserva sus
  documentos y no crea duplicados.
- La cotización aceptada **cuenta como convertida** en los reportes y deja de contar como cotización
  abierta (eso es lo que mide una tasa de conversión). Consecuencia para el diseño de datos: el registro
  debe guardar cuándo fue cotización y cuándo pasó a venta, para calcular la conversión por periodo.

- Cuando falta un dato obligatorio, el bot **no registra**: la venta o cotización se queda como
  borrador y el bot pregunta por lo que falta. No existen ventas "incompletas" registradas.
  Consecuencia de diseño: varios borradores a la vez por vendedor, con vigencia de días (hoy es uno
  solo y caduca en horas), y poder retomar uno con "sigue lo de Javier".
- Una cotización exige titular con apellido, destino, fechas de salida y regreso, y precio.
- Una venta exige titular con apellido, destino, fecha de salida, precio, moneda (pesos si no se
  dice), comisión, proveedor (del directorio) y fecha límite de pago. El resto es opcional.
- Al convertir una cotización en venta, el bot pide solo los datos que le falten para cumplir las
  reglas de venta, y el registro queda como borrador hasta tenerlos.
- Un cliente que solo pregunta precio, sin fechas exactas, **queda fuera**: no se registra ni como
  cotización ni como prospecto.

- Seguimiento de cotizaciones: automático. Al registrarla, el bot fija una fecha de seguimiento
  (propuesta: 3 días, ajustable por franquicia) y ese día le escribe al vendedor con tres salidas:
  sigue interesado (se pospone), aceptó (se convierte en venta) o se cayó (se cierra como perdida, con
  motivo). Máximo tres avisos; luego pregunta si la cierra.
- Cada respuesta al aviso se guarda como una línea con fecha en un **historial de seguimiento**, no en
  el campo de notas actual (un solo texto que se pisa).
- Una cotización que se cae se cierra como perdida, con motivo, y cuenta así en la conversión.

- Consultar (solicitud 4), cuatro tipos: sobre una venta o cotización, buscar o listar, sobre el
  contenido de un documento, y en agregado. Reglas: con más de una coincidencia el bot pregunta cuál
  mostrando dos o tres datos; si el dato no existe dice "no tengo ese dato" y ofrece pedirlo, nunca lo
  inventa; las listas muestran máximo 5 y ofrecen ver más; todos ven todas las ventas de la
  franquicia y solo editan las suyas, pero las comisiones de cada persona solo las ve ella y el dueño
  ve todas.

- Fecha de la venta (y de la cotización): es el día en que se hizo, no el día de captura. El bot la
  propone (la del documento si la trae; si no, hoy) y la muestra dentro del resumen de confirmación
  para que se corrija ahí mismo. Es editable después. Hoy se pone la de hoy sin mostrarla.

- Cambiar un dato (solicitud 5), siete reglas: (1) los datos de dinero o plazos piden confirmación
  y los demás se aplican y se avisa; (2) los obligatorios no se pueden dejar vacíos, solo cambiar;
  (3) solo el folio y la etapa son fijos, la fecha de venta sí se cambia; (4) todo cambio queda en un
  historial con quién, cuándo y valor anterior; (5) cada quien cambia lo suyo y el dueño de la
  franquicia cualquiera; (6) una venta cancelada no se edita, **salvo el motivo de la cancelación**, que se puede corregir y
  queda en el historial; cambiarlo a o desde "error de captura" pide confirmación porque cambia los reportes
  (decisión del 26-sep tras ver tres correcciones de motivo en 4 días de uso real); (7) al cambiar datos del
  cliente el bot pregunta si aplica a todas sus ventas o solo a esta.

- Cancelar (solicitud 6): (1) el motivo es obligatorio y se elige de una lista numerada; (2) el bot
  pide confirmación con botones antes de cancelar; (3) si hay abonos, los menciona y solo registra, no
  calcula reembolsos; (4) cada quien cancela lo suyo y el dueño de la franquicia cualquiera;
  (5) reactivar solo lo hace el dueño desde el panel, no por WhatsApp: si alguien lo pide por WhatsApp el bot
  lo explica y ofrece avisar al dueño (hubo tres peticiones así en 4 días; revisar tras el uso si conviene dejar
  que el dueño lo haga por WhatsApp con confirmación); pedir "borrar" o "eliminar" una operación se trata como
  cancelar: el bot explica que no se borra para que quede el historial y sigue con el motivo; (6) al cancelar se apagan los
  recordatorios y seguimientos y se conservan los documentos. "Error de captura" sigue como hoy: no
  cuenta en reportes y la venta sigue visible en la lista.

- Guardar un archivo (solicitud 7): el **tipo de documento es obligatorio** porque el archivo se pide
  de vuelta por su tipo. El bot lo deduce (del documento, el nombre del archivo y el mensaje) y si no
  está seguro pregunta. Lista de tipos: itinerario, cotización, voucher (confirma un servicio
  reservado), comprobante de pago (prueba de un pago), identificación, pasaporte y otro. Voucher y comprobante van
  separados.
  Identificación y pasaporte se guardan y se pueden pedir de vuelta, pero **no se transcriben** ni se
  usan para contestar preguntas (datos personales). Los demás tipos sí se transcriben.
  Si se pide un tipo del que hay varios: vouchers se muestran para elegir; de itinerarios se manda el
  más reciente y se avisa que hay más.

- Guardar un archivo, seis reglas: (1) si el mensaje o el nombre del archivo dice de quién es, se
  guarda directo y el bot confirma; (2) si no sabe de cuál, pregunta y guarda el archivo en espera,
  una respuesta corta lo resuelve; (3) con dos posibles, pregunta cuál; (4) el PDF se lee y se guarda
  su texto (salvo identificación y pasaporte), y si no se puede leer se guarda igual y se avisa;
  (5) una liga se guarda como liga y con el texto de su página; (6) el mismo archivo dos veces avisa
  "ya lo tenía" y no se duplica.

- Pedir un archivo de vuelta (solicitud 8), seis reglas: (1) se entrega como adjunto de WhatsApp, y si
  es una liga se manda la liga; (2) si no hay de ese tipo, el bot lo dice y ofrece decir qué documentos
  sí tiene; (3) con varios: vouchers para elegir, itinerarios el más reciente con aviso; (4) si es muy
  pesado para WhatsApp (unos 16 MB, por confirmar) se manda una liga de descarga; (5) cualquiera de la
  franquicia pide documentos de cualquier venta, excepto identificación y pasaporte, que solo los pide
  el dueño de esa venta o el dueño de la franquicia; (6) cada documento entregado deja registro de
  quién lo pidió y cuándo.

- Apuntar un pago (solicitud 9), ocho reglas; el bot solo registra, no cobra: (1) siempre confirma
  monto y venta antes de guardar; (2) la moneda es la de la venta y, si el pago viene en otra, pregunta
  su equivalente; (3) propone la fecha del pago (hoy) y se corrige en el resumen; (4) un comprobante
  enviado junto con el abono se guarda como documento tipo comprobante de pago ligado a ese abono;
  (5) solo a ventas: a una cotización responde que primero se convierta, y una venta cancelada no
  recibe pagos; (6) un pago mayor al saldo avisa y pide confirmar, no se bloquea; (7) un abono igual
  (monto, fecha y venta) pregunta si es otro; (8) corregir un abono se permite con confirmación e
  historial, y borrarlo no se hace por WhatsApp.

- Poner un recordatorio (solicitud 10), ocho reglas: (1) siempre confirma cómo entendió el cuándo;
  (2) hora por defecto 9:00 am hora de México; (3) si la fecha ya pasó o es ambigua, pregunta;
  (4) con venta, el aviso la incluye; (5) es solo para quien lo pide; (6) ver, cambiar y quitar
  recordatorios también por WhatsApp; (7) nunca avisa entre las 10 pm y las 7 am, espera hasta las
  8 am; (8) al avisar ofrece los botones "Hecho" y "Posponer".

- Directorio de proveedores (solicitud 11), ocho reglas: (1) el nombre del proveedor es único y si ya
  existe uno igual o parecido el bot avisa y pregunta si es el mismo; (2) cada contacto lleva nombre y
  al menos un teléfono o un correo; (3) un proveedor puede quedar sin contactos; (4) se consulta por
  proveedor o por persona y, con varias coincidencias, se pregunta cuál; (5) borrar un proveedor o un
  contacto pide confirmación con botones y las ventas conservan los nombres; (6) todos consultan y
  agregan, y solo el dueño de la franquicia cambia y borra; (7) la carga inicial se hace una sola vez,
  fuera del chat, con revisión de duplicados y un reporte de lo que entró; (8) al registrar una venta
  el proveedor se elige del directorio y, si no existe, el bot ofrece agregarlo.

- Preguntas generales y consejos de venta (solicitud 12), seis reglas: (1) respuestas breves;
  (2) lo legal, lo fiscal y lo específico de un proveedor no se contesta de memoria, se dice que no se
  sabe con certeza y se ofrece el contacto del proveedor; (3) avisa cuando es una recomendación general;
  (4) una pregunta sobre una venta concreta se trata como consulta; (5) nunca inventa precios, tarifas,
  fechas ni horarios; (6) los temas ajenos al trabajo se rechazan con amabilidad.

- Preguntar y entender la respuesta corta (solicitud 13), ocho reglas: (1) cada pregunta queda ligada
  a su borrador o tarea y la respuesta corta se lee contra la última pregunta; (2) con varios
  borradores, la pregunta dice de cuál trata; (3) si la respuesta puede ser de otro borrador, el bot
  pregunta cuál en vez de adivinar; (4) una sola pregunta por turno, juntando lo que falte; (5) un
  "no" o un "espera" nunca confirma, confirmar exige un sí claro o el botón; (6) si el usuario cambia
  de tema, se atiende lo nuevo y el borrador queda esperando; (7) borradores sin respuesta: recordatorio
  a 1 día y a 3 días, y a los 7 días aviso de que se descarta (números propuestos por Claude, por
  confirmar en uso); (8) cuando no entiende, lo dice y ofrece opciones en vez de repetir el resumen; (9) un saludo no es una
  solicitud: recibe una presentación corta con tres ejemplos de lo que puede hacer (decisión del 26-sep).

- Avisos del bot por su cuenta (solicitud 14), ocho reglas: (1) avisa de pagos por vencer, salida
  próxima y seguimiento de cotizaciones; (2) fecha límite de pago: 7 días, 3 días y 1 día antes; viaje:
  3 días antes de la salida (números propuestos por Claude); (3) al dueño de la venta y, si el pago
  ya venció sin registrarse, también al dueño de la franquicia; (4) si ya se pagó o se canceló, no
  avisa; (5) botones "Registrar pago" y "Entendido"; (6) varios avisos el mismo día se juntan en un
  solo mensaje; (7) nunca de noche, el envío es a las 9 am hora de México; (8) si la fecha límite pasó
  sin pago, avisa cada día durante tres días y luego pregunta si se cancela la venta.

## Restricciones técnicas para la etapa de diseño del grafo

- **Mensajes que inicia el bot** (avisos, recordatorios, seguimiento): WhatsApp solo permite que el bot
  escriba primero, fuera de las 24 horas desde el último mensaje del vendedor, con **plantillas
  aprobadas por Meta**; no se puede mandar texto libre. Cada tipo de aviso necesita su plantilla.
  Afecta a las solicitudes 10 y 14 y al seguimiento de cotizaciones. Decidir al diseñar los nodos.

## Pendiente

- Las 14 solicitudes tienen sus datos obligatorios, sus riesgos y sus reglas acordados. Siguiente
  paso: derivar de ahí la taxonomía de objetos, herramientas, acciones y memoria.
- Quién puede hacer qué: hoy solo el dueño edita ventas ajenas.
- Lo que se vaya descubriendo con el uso.
