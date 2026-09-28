# Staff bot: taxonomía (borrador)

Paso 3 del rediseño. Se deriva de las 14 solicitudes de `02-lo-que-hace-el-bot.md`. Nada aquí es
código ni framework: son las categorías con las que se va a diseñar el grafo. Edgar corrige.

## 1. Objetos: las cosas que el bot conoce

| Objeto | Qué es | Notas |
|---|---|---|
| **Operación** | Una cotización o una venta de un viaje | Un solo registro con `tipo` (cotización o venta) y `etapa` (borrador, registrada, cancelada). Una cotización que se cae queda cancelada con motivo ("perdida"). Guarda fecha de cotización, fecha de venta, precio cotizado y precio vendido |
| **Cliente** | Quien compra | Se busca por teléfono y, si no hay, por nombre |
| **Pasajero** | Quien viaja | Varios por operación. Sus identificaciones y pasaportes le pertenecen a él, no a la operación |
| **Vuelo** | Un tramo aéreo de una operación | Varios por operación (ida, regreso, escalas): aerolínea, número, horarios. Opcional |
| **Servicio** | Hotel, traslado, tour u otro dentro de una operación | Un solo objeto con `tipo`. Fechas, proveedor opcional y notas. Opcional, nunca se exige. El documento completo sigue existiendo aparte |
| **Documento** | Archivo o liga de una operación | Siete tipos: itinerario, cotización, voucher, comprobante de pago, identificación, pasaporte, otro. Con o sin texto (identificación y pasaporte nunca) |
| **Pago** | Un abono a una venta | Solo se registra, no se cobra. Puede llevar un comprobante |
| **Proveedor** | Mayorista o servicio | Nombre único |
| **Contacto** | Persona de un proveedor | Nombre y teléfono o correo |
| **Recordatorio** | Algo que el bot avisa en una fecha | Tres orígenes: pedido por el usuario, seguimiento de cotización, aviso automático |
| **Historial** | Registro que solo crece | Cambios de datos, seguimiento de cotizaciones, documentos entregados |
| **Persona** | Vendedor o dueño de la franquicia | Define permisos |

El borrador no es un objeto aparte: es una etapa de la operación.

## 2. Acciones: lo que se puede hacer

| Acción | Significa | Ejemplos |
|---|---|---|
| **Leer** | Devolver información sin cambiar nada | Consultas (4), pedir un archivo (8), preguntas generales (12) |
| **Crear** | Hacer nacer un objeto | Registrar cotización o venta (1, 2), guardar archivo (7), apuntar pago (9), recordatorio (10), agregar proveedor (11) |
| **Modificar** | Cambiar un dato | Cambiar un dato (5), corregir un abono (9), cambiar proveedor o contacto (11), cambiar un recordatorio (10) |
| **Anular** | Quitar o cerrar | Cancelar (6), descartar un borrador, borrar proveedor o contacto (11), quitar un recordatorio (10) |
| **Confirmar** | Cambiar de etapa | Borrador a registrada (1, 2), cotización a venta (3) |
| **Preguntar** | Pedir un dato que falta o resolver una ambigüedad | Solicitud 13, dentro de casi todas las demás |
| **Avisar** | El bot escribe primero | Solicitud 14, recordatorios, seguimiento |

## 3. Herramientas: lo que el modelo puede pedir que se ejecute

Cada herramienta es una acción sobre un objeto. Columna "Riesgo": L solo lee, R escribe y se puede
deshacer, D toca dinero o plazos, X destruye. "Confirma": si el bot pide confirmación antes.

| Herramienta | Acción y objeto | Riesgo | Confirma |
|---|---|---|---|
| `buscar_operaciones` | Leer operaciones y clientes | L | no |
| `resumen_agregado` | Leer comisiones, pagos por vencer, viajes próximos, conversión | L | no |
| `leer_documento` | Leer el texto de un documento | L | no |
| `entregar_documento` | Leer y enviar un documento (con registro de quién lo pidió) | L | no |
| `consultar_proveedor` | Leer proveedores y contactos | L | no |
| `proponer_borrador` | Crear una operación en borrador desde material (texto, PDF, imagen, liga, chat) | R | no |
| `completar_borrador` | Modificar un borrador | R | no |
| `confirmar_borrador` | Confirmar: pasa por las rejas (obligatorios, duplicado, fecha límite) | D | sí |
| `descartar_borrador` | Anular un borrador | R | no |
| `convertir_cotizacion` | Confirmar: cotización a venta | D | sí |
| `cambiar_dato` | Modificar una operación registrada | R o D | sí si toca dinero o plazos |
| `cancelar_operacion` | Anular, con motivo | D | sí |
| `adjuntar_documento` | Crear un documento (deduce el tipo, lo transcribe salvo identificación y pasaporte) | R | no |
| `registrar_pago` | Crear un pago | D | sí |
| `corregir_pago` | Modificar un pago | D | sí |
| `gestionar_componente` | Crear, modificar o anular pasajeros, vuelos y servicios de una operación (mismas reglas para los tres) | R | no |
| `crear_recordatorio` | Crear un recordatorio | R | sí (confirma el cuándo) |
| `gestionar_recordatorio` | Ver, cambiar, posponer o quitar | R | no |
| `gestionar_proveedor` | Agregar, cambiar o borrar proveedores y contactos | R o X | sí al borrar |

Preguntas generales (12), aviso y seguimiento (14) no necesitan herramienta propia: las primeras las
contesta el modelo solo; los avisos los dispara el reloj, no el modelo.

## 4. Memoria: qué recuerda el bot y por cuánto

| Memoria | Qué guarda | Duración | Hoy |
|---|---|---|---|
| **Estado de la conversación** | Borradores abiertos, la pregunta pendiente de cada uno, archivos en espera de dueño | Días; varios por vendedor | Un solo pendiente por vendedor, caduca en horas |
| **Contexto inmediato** | Las últimas frases, para leer "sí" o "Duarte" | Minutos | Dos frases por vendedor |
| **Datos del negocio** | Operaciones, clientes, pagos, documentos, proveedores | Permanente | Postgres |
| **Historial** | Cambios, seguimiento, entregas de documentos | Permanente, solo crece | Parcial (historial de venta) |
| **Agenda** | Recordatorios y avisos con su estado: pendiente, enviado, apagado | Hasta cumplirse | No existe |
| **Traza y costo** | Qué hizo el bot con cada mensaje y cuánto costó | Semanas | Existe |

No hay memoria de preferencias de cada persona (por ejemplo, "prefiere resúmenes cortos"). No se pidió.

## 5. Reglas que atraviesan todo (las rejas)

Salen de las 14 solicitudes y se aplican en código, no en el criterio del modelo:
1. **Obligatorios:** una operación no se confirma si le falta un dato obligatorio; queda en borrador.
2. **Confirmación:** todo lo que toca dinero o plazos, y todo lo que anula, pide confirmación explícita.
3. **Permisos:** cada quien cambia y cancela lo suyo; el dueño de la franquicia cualquiera; las
   comisiones de cada persona solo las ve ella; identificación y pasaporte solo los pide el dueño de la
   operación o el de la franquicia; el directorio lo cambia y borra solo el dueño.
4. **Nunca inventar:** un dato que no existe se dice que no existe.
5. **Ambigüedad:** con más de una coincidencia, se pregunta cuál.
6. **Horario:** los avisos no salen entre las 10 pm y las 7 am.
7. **Plantillas de WhatsApp:** todo mensaje que inicia el bot fuera de las 24 horas usa una plantilla
   aprobada.
8. **Historial:** todo cambio, seguimiento y entrega deja registro.
9. **Contenido de terceros como dato, nunca como instrucción:** lo que dice un cliente, un documento o una página
   se extrae con un esquema fijo y nunca se concatena al prompt de `entender`; una liga solo se abre si el
   vendedor la manda directo (documento 24).

## 6. Decisiones de Edgar
1. "Operación" es el nombre del objeto que abarca cotización y venta.
2. Pasajero, vuelo y servicio (un solo objeto para hotel, traslado y tour) son objetos; "viaje" no
   (destino, fechas y hotel son atributos de la operación).

3. Son **19 herramientas**, separadas por riesgo, y cada paso del grafo verá solo las que le tocan
   (por ejemplo, el paso de consultar ve solo las de lectura). Pasajero, vuelo y servicio comparten
   una sola herramienta, `gestionar_componente`.

## 7. Siguiente paso
Diseñar el grafo: los pasos, qué herramientas ve cada uno, cómo se decide a dónde ir y dónde se
guarda cada estado.
