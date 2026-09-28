# Staff bot: diseño del grafo (borrador)

Paso 4 del rediseño. Se construye sobre `04-taxonomia.md`. Edgar corrige.

## 1. Decisión: qué es un hilo (decidida)

- Un **hilo por vendedor**: `thread_id = franquicia:vendedor`, el equivalente a su chat de WhatsApp.
- Los **borradores viven en la base de datos**, como operaciones con etapa `borrador`. No están
  dentro del estado del grafo.
- El **estado del grafo** solo guarda lo de la conversación: el mensaje actual, quién escribe, la
  pregunta pendiente y las últimas frases.
- Por qué: los borradores duran días y no deben depender de cuánto se conserve un checkpoint; el
  estado se queda chico; encaja con que el borrador es una etapa de la operación.
- Costo: la regla de "¿de cuál borrador es esta respuesta?" la escribimos nosotros dentro del
  grafo, leyendo la pregunta pendiente.
- Este es un patrón común y defendible, no una regla universal. Verificado contra la documentación
  de LangGraph el 26-sep-2026 (ver sección 4).

## 2. Estado del grafo (borrador)

Lo que viaja de paso en paso dentro del hilo:

| Grupo | Campos | Para qué |
|---|---|---|
| **Entrada** | Texto, botón tocado, archivos (nombre, tipo, ruta), momento | Lo que llegó en esta ráfaga |
| **Usuario** | Persona (id, nombre, rol: vendedor o dueño), franquicia | Permisos y a quién pertenece cada cosa |
| **Conversación** | Pregunta pendiente (sobre qué operación, qué dato o decisión, qué opciones se dieron); últimas frases; operación activa (puntero) | Entender respuestas cortas |
| **Decisión** | Qué solicitud detectó el paso de entender (una de las 14) y sobre qué operación | Lo que el siguiente paso necesita para actuar |
| **Salida** | Texto a enviar, botones, adjuntos | Lo que se le responde al usuario |
| **Control** | Identificador de traza, errores, número de reintentos; contador de vueltas de consultar; versión de la operación leída (cambiar y cancelar); puntero al documento pendiente | Observabilidad, fallas y lo que piden los subgrafos 06 a 09 |

**No va en el estado** (vive en la base de datos y se consulta con herramientas): operaciones,
borradores, clientes, documentos, pagos, proveedores, recordatorios, historial.

## 3. Puntos abiertos
1. Los **archivos en espera de dueño** (llegó un archivo y falta saber de cuál operación es): ¿dónde
   viven? Propuesta: en la base de datos, como documentos sin operación y marcados pendientes; el
   estado solo guarda el puntero.
2. **Ráfagas:** varios mensajes seguidos se juntan en una sola entrada. ¿Se juntan antes de entrar al
   grafo (como hoy) o dentro?

## 4. Verificado contra la documentación de LangGraph (26-sep-2026)

**Confirmado:**
- Un hilo se identifica con `thread_id`. El checkpointer guarda instantáneas del estado por hilo y es la
  memoria de corto plazo de ese hilo. Usar un guardado durable (Postgres) en producción, no el de
  memoria.
- Las interrupciones necesitan un checkpointer durable y el mismo `thread_id`; se reanudan con
  `Command(resume=...)`.
- Para datos entre hilos y de largo plazo, LangGraph tiene el **Store**, que es distinto a nuestros
  datos del negocio. Nuestras tablas de Postgres accedidas con herramientas no lo contradicen, pero no
  son el Store.
- La documentación recomienda políticas de retención para que los checkpoints no crezcan sin límite.
  Eso apoya no guardar borradores de varios días dentro del checkpoint.
- Corrección: la documentación NO dice literalmente "mantén el estado chico"; eso era inferencia mía.

**Cambia el diseño:**
- Al reanudar, el nodo se vuelve a ejecutar **desde el principio**. Todo lo que esté antes del
  `interrupt` se repite. Lo que escriba en la base, llame al modelo o mande un mensaje antes de la
  pausa debe ser idempotente o ir en otro nodo. Por eso el nodo que pregunta debe ser aparte y sin
  efectos antes de preguntar.
- No envolver `interrupt()` en un `try/except` sin cuidado: atrapa la pausa.

**Corrección a lo que dije antes:** dije que LangGraph no trae reloj. Sí trae cron jobs, pero en el
LangGraph Platform (el servicio de LangChain), no en la librería sola. Con la librería solos,
el disparo de avisos lo hacemos nosotros.

**Nuevo y relevante para las ráfagas:** el Platform ofrece estrategias para varios mensajes en un mismo
hilo: encolar (esperar a que termine el primero), interrumpir, rechazar y revertir. "Encolar" encaja
con nuestra ráfaga. Igual, solo en el Platform; con la librería sola lo resolvemos nosotros.

**No verificado:** precio y hosting del Platform, y cómo se integra con Postgres y Twilio.

Fuentes: docs.langchain.com/oss/python/langgraph/persistence, .../interrupts,
docs.langchain.com/langgraph-platform/enqueue-concurrent, docs.langchain.com/langsmith/cron-jobs.

## 5. Costo del LangGraph Platform (LangSmith Deployment), verificado el 26-sep-2026

Fuente oficial: langchain.com/pricing. Los números de blogs de terceros se dejan fuera: hubo un
cambio de precios en julio de 2026 y no coinciden entre sí.
- **Developer:** $0 por asiento al mes, hasta 5 mil trazas.
- **Plus:** $39 por asiento al mes, hasta 10 mil trazas, y **un** deployment pequeño incluido. Los demás
  se cobran por recursos consumidos (cómputo y memoria del servidor y de su base de datos).
- **Autohospedar el servidor del Platform:** solo en el plan Enterprise (precio a la medida).
- La **librería de LangGraph** es de código abierto y corre en cualquier servidor sin costo de licencia.
  Eso no es lo mismo que el Platform.

Consideraciones para Voyage:
- $39 por asiento al mes más el cómputo pesa frente a un costo total proyectado de unos $225 al mes con
  20 franquicias.
- El Platform en la nube aloja el estado de las conversaciones en infraestructura de LangChain: habría
  que revisar el contrato de tratamiento de datos, dado que hay datos personales de clientes.

**Recomendación:** empezar con la librería sola en Railway. El reloj de avisos y las ráfagas los
resolvemos nosotros (ya existe una cola con reclamo atómico). Reevaluar el Platform si mantener eso
se vuelve una carga.

## 6. Opciones de despliegue según la documentación oficial (26-sep-2026)

Fuente: docs.langchain.com/langsmith/deployment y /langsmith/self-hosted. Son cuatro formas de
desplegar el **servidor de agentes** de LangSmith:
1. **Nube:** LangChain lo administra en AWS y GCP. Requiere plan Plus o superior.
2. **Híbrida:** LangChain administra el plano de control; tú alojas el servidor y los datos.
3. **Autoalojada con plano de control:** todo en tu Kubernetes. Requiere plan Enterprise.
4. **Servidor independiente:** Docker, Compose o Kubernetes. Tú pones PostgreSQL, Redis y una licencia
   de LangSmith; no hace falta plano de control.

La documentación asigna cada una a una necesidad (administrado: nube; datos en tu red: híbrida;
residencia total o sin internet: autoalojada; solo el servidor de agentes: independiente).

**Lo que la documentación NO dice:** qué plan exige la licencia del servidor independiente; costos;
cuál elegir para un equipo pequeño; qué trae el servidor que no traiga la librería (cron, ráfagas,
autenticación).

**Ojo:** correr la librería dentro de nuestro propio servicio no es una de esas cuatro opciones: son
formas de desplegar el servidor de LangSmith. La librería sola queda fuera de esta lista.

**Consecuencia:** la documentación no contesta cuál conviene a Voyage. La decisión queda por criterio
propio (ver sección 5). Para resolver la duda de la licencia del servidor independiente habría que
preguntarle a LangChain.

## 7. Qué trae el servidor y qué no la librería (documentación oficial, 26-sep-2026)

- **La librería** de LangGraph tiene licencia **MIT**. El README no dice si se debe o no correr en
  producción sin LangSmith, pero tampoco lo restringe: presenta LangSmith Deployment como un
  complemento opcional.
- **El servidor de agentes** (parte de LangSmith Deployment) agrega: persistencia en PostgreSQL con el
  checkpointer inyectado, cola de tareas con Redis para ejecuciones en segundo plano, cron jobs,
  transmisión de eventos, y el Store de memoria de largo plazo.
- **Cron jobs:** confirmado que son una función de LangSmith Deployment, no de la librería sola. Se
  definen en UTC.
- **No dicen:** qué hay que construir a mano si se usa solo la librería, qué plan o licencia exige el
  servidor independiente, ni si la librería sola es recomendable en producción. Doble mensaje y
  autenticación tampoco se tratan en esas páginas.

**Consecuencia:** con la librería sola, el reloj de avisos, la cola de segundo plano y las ráfagas los
construimos nosotros. La documentación no dice que la librería sola sea inadecuada para producción,
pero tampoco lo recomienda: eso queda como riesgo a probar.

## 8. Decisiones sobre el framework (26-sep-2026)

- Se construye con **LangGraph** (la librería, en nuestro propio servidor) y **LangChain** como piezas
  opcionales. No se usa Deep Agents (pensado para agentes autónomos de tareas abiertas, lo contrario de
  un flujo con reglas fijas). No se usa el Platform ni LangSmith por ahora, con un umbral de revisión y un diseño para
  prenderlo sin rehacer código (documento 23).
- Qué dice la documentación: LangGraph para control fino, ejecución durable, intervención humana y
  persistencia; LangChain para personalizar un agente; quien apenas empieza con agentes suele arrancar por
  las abstracciones de LangChain. Son independientes: "no necesitas LangChain para usar LangGraph".
- Criterio de Claude: construir el grafo con LangGraph y añadir piezas de LangChain solo donde ahorren
  trabajo.
- Prueba de concepto: rama `spike/langgraph-solicitud-7`. 9 de 9 comprobaciones de la solicitud 7 pasaron
  con SQLite, incluida una reanudación en otro proceso. Sin cubrir: Postgres, varios borradores a la vez,
  mensajes simultáneos, PDFs, avisos.

## 9. Puntos abiertos resueltos (26-sep-2026, confirmados por Edgar)

1. **Archivos en espera de dueño:** el archivo vive en el almacén y en la base de datos como documento
   sin operación, marcado pendiente. El estado del grafo guarda solo su identificador. Apoyo: varias
   fuentes de terceros coinciden en no meter archivos en el estado, porque el estado se escribe en el
   checkpoint después de cada nodo (no es una regla oficial).
2. **Ráfagas:** se juntan **antes** de entrar al grafo, con la cola que ya existe. La documentación de
   LangGraph solo encola mensajes y los procesa uno por uno (no los junta); quien necesita agruparlos
   lo hace por fuera.

## 10. Pasos del grafo (confirmados por Edgar)

Entrada: el mensaje ya con la ráfaga junta, o el reloj. Diagrama: artefacto "Grafo del staff bot v2".

- **Entender:** un modelo con salida estructurada clasifica la solicitud (patrón *routing* de la
  documentación oficial). Tiene una salida "no está claro" que pregunta en vez de adivinar.
- **Un paso por grupo de solicitudes**, cada uno con sus herramientas (ninguno ve más de cinco):
  registrar y convertir (1, 2, 3); consultar y preguntas generales (4, 12); cambiar y cancelar (5, 6);
  documentos (7, 8); pagos (9); recordatorios (10); proveedores (11).
- **Confirmar antes de escribir:** una sola pieza reutilizable (rejas en código, pausa para confirmar,
  escribir) conectada a todo paso que escribe. Lo que solo lee va directo a responder. Documentos se
  guardan sin pausa.
- **Responder:** arma mensaje, botones y adjuntos y guarda el contexto inmediato.
- **Avisar:** entrada del reloj (avisos, recordatorios, seguimiento), con plantillas de WhatsApp.
- En los pasos que escriben se desactivan las llamadas paralelas de herramientas.
- Apoyo: la documentación oficial respalda el patrón routing y la pausa humana antes de acciones; los
  subgrafos por dominio y confirmar solo lo que escribe vienen de guías de terceros. Cuántas herramientas
  por paso es criterio propio.

## 11. Siguiente
Diseñar cada paso con detalle. Hechos: registrar y convertir (06), consultar (07), cambiar y cancelar (08) y
documentos (09). Ya están también pagos (10), recordatorios (11) y proveedores (12). Faltan las piezas compartidas (`entender`,
`pedir_dato`, `confirmar_antes_de_escribir`, `responder`, `avisar`).

## 12. Diseño previo (26-sep-2026, confirmado por Edgar)

Proceso seguido: "Thinking in LangGraph" (docs.langchain.com/oss/python/langgraph/thinking-in-langgraph).
Diagrama, esquema del estado, errores y caso de punta a punta en el artefacto "Diseño previo del staff bot".

**Tipos de nodo:** entender = modelo; pedir_dato y confirmar_antes_de_escribir = entrada del usuario;
responder y falla_inesperada = acción; avisar = recuperación y acción; los siete grupos son subgrafos que
mezclan tipos y se detallan por dentro (un nodo hace una sola cosa).

**Errores:**
1. Pasajeros: reintento con espera creciente y aleatoriedad (`RetryPolicy`), máximo 3, solo en pasos
   seguros de repetir. No se reintentan errores de programación.
2. El modelo se equivoca en un argumento: guardar el error en el estado y reintentar una vez; si
   persiste, preguntar al usuario.
3. El usuario debe arreglar algo: pausar y preguntar.
4. Inesperado: traza, cola de fallidos y mensaje breve; alerta al dueño si ocurre al escribir o si pasan
   3 en 10 minutos (umbrales propuestos por Claude).
5. Nunca datos a medias: una transacción por escritura y clave de idempotencia por mensaje (el identificador
   de Twilio).
6. Mensajes que fallan tras los reintentos: cola de fallidos para revisión manual.

**Añadidos por las prácticas actuales:** responder rápido al webhook y procesar después de guardar el
mensaje (verificar los límites de tiempo de Twilio antes; hoy el webhook espera 12 s por las ráfagas);
vigilar reintentos, fallas de herramientas, latencia, costo por mensaje y respuestas vacías.

**Estado:** datos crudos, no texto formateado; los archivos por referencia; la salida con esquema propio.

## 13. Puntos por verificar o decidir
1. ~~Qué hace LangGraph si llega un mensaje nuevo mientras hay una pausa abierta~~ **Resuelto con la prueba de la
   sección 15 (27-sep-2026).**
2. Límites de tiempo del webhook de Twilio y diseño de responder rápido y procesar después.
3. Compatibilidad de conversaciones pausadas cuando cambia el grafo (la documentación no lo cubre).
4. Detalle interior de las piezas compartidas: `entender`, `pedir_dato`, `confirmar_antes_de_escribir`, `responder`
   y `avisar`. Los siete subgrafos ya están diseñados (documentos 06 a 12).
5. Modelo de datos de los objetos nuevos; reloj de avisos y plantillas; plan de pruebas y transición.

## 14. Ajustes tras diseñar los subgrafos 06 a 09 (26-sep-2026)
Al bajar al detalle cambiaron cosas de las secciones 10 y 12; esto las corrige.
1. **Audio:** se transcribe a texto **antes** de entrar al grafo, junto con guardar el mensaje y juntar la
   ráfaga (decisión del documento 06). El grafo nunca ve audio. **Actualizado el 28-sep-2026:** juntar la
   ráfaga ya no es "la cola que ya existe" del bot viejo (ventana fija desde el primer mensaje); se construyó
   con una ventana de cola que se reinicia con cada mensaje nuevo (documento 25).
2. **Herramientas frente a nodos:** la lista de 19 herramientas y el criterio "ningún paso ve más de cinco"
   ya no describen el diseño. Casi todo resultó ser un nodo de código con reglas fijas; solo en consultar
   el modelo elige entre herramientas (4, de solo lectura, con tope de 5 vueltas). Los nodos donde decide
   el modelo están listados por paso en el diagrama "Grafo del staff bot v2". La lista de 19 en `04-taxonomia.md`
   queda como inventario de operaciones, no como lo que ve el modelo; no la he reescrito.
3. **Confirmación:** la pieza es compartida pero no todo lo que escribe pasa por ella: los documentos se
   guardan sin pausa y un cambio que no toca dinero ni plazos se aplica y se avisa (documento 08).
4. **Estado:** se añaden el contador de vueltas de consultar, la versión leída de la operación y el puntero
   al documento pendiente (sección 2).
5. **Falla inesperada** se dibuja también en el grafo v2.
6. ~~Contradicción abierta~~ **Resuelta por la prueba de la sección 15:** una respuesta a una pregunta pendiente
   **debe** pasar por `entender` y reanudarse con `Command(resume=...)`. Un `invoke()` normal sobre un hilo pausado
   no la retoma: arranca un turno nuevo desde `START` y **abandona la pausa anterior sin ningún error**. El
   diagrama de secuencia de Javier y Norma (sección 12) queda correcto tal como está; lo que había que corregir
   era la suposición del documento 06, ya alineada con el 13.
7. **Consultar el directorio de proveedores (solicitud 11) se enruta a consultar (paso 4, 12), no a proveedores:**
   la herramienta `consultar_proveedor` es de solo lectura y ya vive ahí. El paso de proveedores solo agrega,
   cambia y borra. `entender` debe clasificar así (documento 12).
8. **`entender` es un subgrafo, no un solo modelo** (documento 13): `leer_contexto`, atajos y compuerta en código, y
   un único nodo de modelo, `clasificar_solicitud`. Corrige la sección 10, que lo describía como un modelo.
9. **`confirmar_antes_de_escribir` es una pieza de siete nodos sin modelo** (documento 14). Las dos primeras
   pausas de esta lista de contradicciones se resuelven allí: la pausa va en su propio nodo, después del que guarda
   la propuesta, y el botón vencido se rechaza en el servidor.
10. **`avisar` sale del grafo** (documento 17): es un proceso aparte que escribe en la bandeja de salida de
    `responder` y no toca el hilo del vendedor. Corrige las secciones 10 y 12, donde `avisar` era un nodo del grafo
    con la entrada "reloj". Motivo: no necesita modelo ni pausas, y así un aviso y un mensaje del vendedor nunca corren a
    la vez sobre el mismo hilo (con la librería sola, serializar eso sería trabajo nuestro; las estrategias de
    encolado son del Platform, sección 4). Consecuencia: `leer_contexto` (documento 13) lee también las últimas
    frases del bot desde la bandeja de salida, para que "ya lo pagó" contestando a un aviso se entienda.
11. **Errores de tope de gasto de Anthropic no se reintentan** (documento 18): el 429 `enforced_spend_limit_reached` no trae
    `retry-after` y el 400 de "specified API usage limits" es un límite propio; se detectan por su código, se alerta al dueño y el bot
    responde con un mensaje de servicio no disponible. Se suman a la estrategia de errores de la sección 12.

## 15. Prueba con Postgres (27-sep-2026, Edgar arrancó Docker)

Hecha con la biblioteca real (`langgraph` 1.2.12, `langgraph-checkpoint-postgres` 3.1.2) contra un Postgres 16 desechable en Docker,
con un grafo mínimo sin modelo (grafo principal con `entender`, un subgrafo con una pausa real). Código y resultados no se
guardan en el repo; quedan aquí resumidos. Cinco resultados:

1. **Una pausa dentro de un subgrafo sí sube al grafo principal**, tal como dice la documentación: se puede leer y reanudar
   desde fuera sin ningún trato especial. **Pero mientras la pausa está abierta, el estado del grafo principal no incluye lo
   que el subgrafo ya calculó** (en la prueba, un campo que un nodo anterior a la pausa había escrito dentro del subgrafo no
   aparecía al consultar el estado de arriba; solo aparece pidiendo el estado anidado, `get_state(config, subgraphs=True)`).
   **Confirma** la decisión de que borradores, propuestas y preguntas pendientes vivan en tablas de Postgres (documento 19)
   y no en el estado del grafo: si dependiéramos del estado de arriba para armar un resumen mientras hay una pausa dentro de
   un subgrafo, ese dato no estaría ahí.
2. **Reanudar tras reiniciar el proceso funciona**, incluso con una conexión y una instancia nuevas del todo (se probó en
   dos procesos de Python separados). Y es más seguro de lo que asumíamos: **solo se repite el nodo exacto que tiene la
   pausa**, no los nodos anteriores que ya habían terminado y quedado guardados. Eso hace innecesario, no solo seguro,
   que `guardar_propuesta` y `guardar_pregunta_pendiente` (documentos 14 y 15) sean idempotentes contra un reintento: como
   son nodos aparte, antes de la pausa, ni siquiera se vuelven a ejecutar.
3. **Un mensaje nuevo con la pausa abierta: encontrado el comportamiento real, y es un riesgo si no se maneja bien.** Un
   `invoke()` normal (no `Command(resume=...)`) sobre un hilo pausado **no lanza ningún error**: arranca un turno nuevo
   desde `START` con los datos del mensaje nuevo, y la pausa anterior **se pierde sin aviso** (ni el mensaje de error, ni
   una marca en el estado; solo se ve comparando el identificador de la pausa antes y después). Al reanudar después, se
   resuelve el turno más reciente, nunca el abandonado. **Consecuencia obligatoria para el diseño:** el código de recepción
   nunca puede llamar a `invoke()` a ciegas; primero debe consultar `get_state()` y decidir con `entender` si lo que llegó
   es la respuesta a la pausa (y entonces usar `Command(resume=...)`) o si de verdad es un tema nuevo (y entonces sí abrir
   un turno nuevo, sabiendo que la pausa vieja se abandona). Esto ya era el diseño del documento 13; la prueba muestra que
   no es una preferencia de estilo, sino la única forma de no perder conversaciones en silencio.
4. **Latencia por modo de durabilidad**, turno de 3 pasos sin modelo, 20 corridas, contra Postgres local:
   `sync` p50 418 ms / p95 445 ms; `async` p50 402 ms / p95 429 ms (parecido a `sync` porque los nodos de la prueba no
   tardan nada; la ventaja de `async` se nota cuando el paso siguiente tarda, como al llamar a un modelo, porque el guardado
   se solapa con esa espera); `exit` p50 48 ms / p95 52 ms, de 8 a 9 veces más rápido, porque escribe un solo punto de
   guardado al final del turno en vez de uno por paso. **Se verificó que una pausa sí sobrevive con `durability="exit"`**
   (una interrupción cuenta como "el grafo devolvió el control", igual que llegar a `END`). **Costo de `exit`:** si el
   proceso se cae a medias de un turno, entre dos nodos que no son la pausa, se pierde ese avance y el turno se reintenta
   completo desde el principio; exige que todos los nodos de un turno toleren repetirse, no solo el nodo con la pausa.
   **Propuesta:** empezar con `durability="exit"` como default, porque nuestros nodos ya se diseñan para ser repetibles
   (documentos 14 y 15), y medir de nuevo con nodos reales de modelo antes de confirmarlo.
5. **Detalles técnicos del documento 19, confirmados:** un esquema propio para las tablas de LangGraph sí funciona,
   abriendo la conexión con `search_path=langgraph,public` antes de llamar a `.setup()` (es una solución de PostgreSQL, la
   biblioteca no tiene parámetro de esquema). `LANGGRAPH_STRICT_MSGPACK` existe y está implementado en el código instalado,
   tal como dice su documentación. **Sigue sin probar:** el método y la columna para podar puntos de guardado viejos; no
   hay uno propio en la biblioteca, así que el trabajo de retención (documento 19) hay que escribirlo nosotros.

**No cubierto por esta prueba:** nodos de modelo reales (se hizo sin llamar a Claude, a propósito, para no gastar), el
comportamiento con varios subgrafos anidados a la vez, y el volumen real de puntos de guardado con uso de producción.
