# Plan de desarrollo del staff bot v2 (borrador, 26-sep-2026)

Las decisiones marcadas como propuesta las resolvió Claude por delegación de Edgar; se pueden revertir. No lleva
fechas ni horas: no hay base para estimarlas sin inventar. Cada fase termina en una **compuerta** medible; las
horas reales del primer corte darán la medida para las siguientes.

## Principios y de dónde salen
1. **Evaluaciones primero.** Anthropic ("Demystifying evals for AI agents") recomienda empezar con 20 a 50 tareas
   sacadas de fallas reales, y advierte que las evaluaciones cuestan más de construir mientras más se esperan.
   Coincide con la regla del CLAUDE.md de tener un conjunto etiquetado antes de iterar.
2. **Lo más simple que funcione.** Anthropic ("Building effective agents") recomienda la solución más simple y
   añadir complejidad solo cuando mejora resultados medibles. El diseño ya es casi todo flujo fijo con modelo en
   14 nodos; el único bucle de agente es consultar (documento 07). Si consultar funciona con una sola llamada con
   herramientas, no se construye el bucle acotado hasta que una evaluación lo pida.
3. **Cortes verticales, no capas.** Fuentes de terceros sobre el patrón *strangler fig*: la reescritura completa
   solo es razonable cuando el sistema es lo bastante pequeño para especificarse entero, y su falla típica es
   pasar meses sin nada que probar. Aquí no hay clientes reales, así que **no se necesita el bot viejo en
   paralelo ni interruptores por franquicia**; se conserva solo hasta la paridad, como punto de comparación en las
   evaluaciones, no como sistema en servicio.
4. **Sin LangSmith por ahora, con la puerta abierta.** LangChain ofrece integración con pytest y evaluación de
   trayectorias en LangSmith (documentación oficial). Decidimos no usarlo hoy; el equivalente son nuestras
   grabaciones (`evals/crm/`) más la ruta que sigue cada mensaje escrita en la traza. Se revisa con un umbral
   numérico (documento 23) y se deja preparado desde el corte 0 para prenderlo sin rehacer código.

## Fase 0: antes de programar
- **Modelo de datos** de los objetos nuevos, en un documento (pasajero, vuelo, servicio, historial, recordatorio,
  proveedor, contacto, propuesta, pregunta pendiente, bandeja de salida, aviso). Cambios solo hacia adelante,
  porque el panel de Next.js lee esas tablas. Los datos de prueba actuales se conservan salvo que Edgar diga otra cosa.
- **Conjunto de evaluación inicial:** 40 a 50 mensajes reales de las trazas con su solicitud correcta, incluidos
  los que fallaron (apellido suelto, archivo sin dueño, respuesta corta ambigua, itinerario leído como venta nueva).
- **Prueba con Postgres** (Docker Desktop): pausa dentro de un subgrafo, llegada de un mensaje con la pausa abierta
  y reanudar tras reiniciar el proceso. Decide la contradicción abierta del documento 05.
- **Tope de gasto** en la consola de Anthropic y presupuesto de unos 100 USD para el desarrollo (documento de costos
  de la conversación: de 40 a 70 estimados, con margen).
- **~~Meta Cloud API en paralelo~~ (cambiado el 26-sep, ver documento 22):** Edgar prefiere quedarse en Twilio, así que la migración a Meta sale
  del camino crítico. Sigue siendo tiempo de calendario registrar el remitente de WhatsApp en Twilio y lograr la aprobación de las seis plantillas
  (la aprueba Meta aunque se envíe por Twilio). Twilio cobra 0.005 dólares por mensaje además de Meta, incluso dentro de la ventana de 24 horas; se mide el volumen real y se decide el cambio con una regla (documento 22).
- **Especificación anclada (spec-anchored), ver la sección de SDD:** (1) tabla regla-caso: cada regla de los documentos 02 a 17
  con al menos un caso de evaluación y la lista de las que no tienen ninguno; (2) contratos escritos: esquema del estado, esquema
  de entrada y salida de cada nodo de modelo, plantillas de mensaje y el modelo de datos; (3) plan y tareas por corte, derivados
  de la especificación; (4) actualizar documento y diagrama en cada cambio, ya incluido en "terminado". Los puntos sin resolver de
  la especificación se marcan con `[NEEDS CLARIFICATION]`, como en Spec Kit.
- **Cuentas de Anthropic (las hace Edgar en la consola, ver la sección de API):** espacio de trabajo de desarrollo con su llave y
  tope, antes del primer gasto de pruebas nuevo.
- **Compuerta:** modelo de datos aprobado, 40 casos etiquetados, tabla regla-caso y contratos escritos, la prueba con Postgres pasa las
  tres pruebas y el espacio de trabajo de desarrollo tiene su tope.

> Las fases 1 a 3 están detalladas con tareas, reglas y compuertas por corte en `21-plan-por-cortes.md`; ese documento manda si difieren.

## Fase 1: esqueleto caminante y primer corte (documentos, solicitudes 7 y 8)
Carpeta `staff_bot_v2/`, ramas cortas a master, un PR por pieza.
- Piezas compartidas mínimas: recepción y ráfaga (ya existe), `entender`, `pedir_dato`, `responder` con la bandeja
  de salida y `enviar` (Twilio tras un adaptador).
- Subgrafo de documentos, porque es donde ya hubo bugs reales y no necesita la confirmación.
- **Compuerta:** los casos de documentos de `evals/crm/conversacion.py` pasan reproduciendo (gratis), el enrutador
  supera al clasificador actual en el conjunto de evaluación, y `sin_nombres_rotos` y `sin_puntos_ciegos` pasan.

## Fase 2: los cortes de paridad
En este orden: **registrar y convertir** (trae `confirmar_antes_de_escribir`), **consultar**, **cambiar y cancelar**,
**pagos**. Cada corte es un PR con su subgrafo, sus casos de evaluación, sus pruebas unitarias de los nodos de código y
su diagrama y documento actualizados.
- **Compuerta de cambio de webhook** (propuesta, umbrales por confirmar con la línea base medida): paridad con el bot
  actual en las solicitudes 1 a 8; en una corrida real (`--real`) pasa igual o mejor que el bot actual en el mismo
  conjunto; cinco días seguidos de uso real de Edgar y Gisela sin pérdida de datos. Al cumplirla se cambia el webhook y
  el código viejo se borra.

## Fase 3: capacidades nuevas, una por una
Recordatorios y `avisar` (dependen de las plantillas de Meta y de la bandeja), proveedores, seguimiento de
cotizaciones, audio (después de probar de 5 a 10 audios reales en español de México con el proveedor de voz).
Cada una entra solo cuando está probada, y puede recortarse sin bloquear las demás.

## Cómo se prueba (pirámide)
1. **Pruebas unitarias de los nodos de código:** son la mayoría de los nodos, puras y gratis.
2. **Evaluación por nodo de modelo** con grabaciones: los 14 nodos de modelo, cada uno con su conjunto pequeño; se
   regraba solo cuando cambia el prompt, el modelo o la herramienta (regla del CLAUDE.md).
3. **Escenarios de conversación completos** (`conversacion.py`), reproducidos gratis.
4. **`--real` una vez al día** o antes de enseñarle algo a alguien.
5. **Compuertas fijas:** `sin_nombres_rotos.py` y `sin_puntos_ciegos.py` siempre; nunca dos corridas en paralelo.
Además, la ruta que siguió cada mensaje (los nodos recorridos) se escribe en la traza y se revisa en los escenarios;
es lo equivalente a evaluar trayectorias.

## Cómo gastar lo menos posible en las pruebas (26-sep-2026)
Ordenadas de más a menos ahorro. La regla de fondo ya es la del CLAUDE.md: reproducir gratis, regrabar solo lo que cambió.

1. **La mayor parte del sistema no toca el modelo.** De unos 120 nodos, solo 14 llaman al modelo; el resto se prueba con
   pruebas unitarias gratis. Criterio propio, apoyado en el diseño.
2. **Lo mecánico del grafo se prueba con un modelo de mentira**, un guion fijo de respuestas: pausas, reanudar, la
   bandeja de salida, la idempotencia, la cola de fallidos. Cuesta $0 y no depende de que el modelo conteste igual. Criterio propio.
3. **Reproducir con grabaciones** en cada cambio de código y en cada PR; **nunca `--real` en CI.** Fuentes de terceros
   (promptcheck, el patrón VCR para LLM) describen lo mismo: grabar una vez, reproducir gratis, y devolver error si el
   prompt no está grabado.
4. **Grabar por llamada, no por caso.** Hoy una grabación es un caso completo y, si cambia un prompt, se regraba el
   caso entero. Si la clave de cada grabación es el resumen (hash) de esa llamada al modelo, un cambio en el prompt de un
   solo nodo regraba solo las llamadas a ese nodo y el resto se reproduce gratis. Los mismos artículos de terceros
   lo llaman modo automático. Requiere cambiar `evals/crm/grabadora.py`; es la mejora con mayor ahorro. **Es una
   propuesta mía y no medí cuánto ahorra.**
5. **Empezar con conjuntos pequeños** (de 20 a 50 casos, según Anthropic) y crecer solo cuando una falla real lo pide, en vez de
   ampliar por ampliar.
6. **Probar la mecánica con el modelo barato** (Haiku) y **medir con el modelo de producción solo en la compuerta**; un
   nodo cuyo modelo de producción es Sonnet se evalúa en Sonnet antes de fijarlo. Criterio propio.
7. **Tope duro de gasto en el ejecutor de pruebas:** suma el uso de tokens y aborta si una corrida pasa de un límite,
   con `max_tokens` acotado y temperatura 0 en las pruebas, y muestra el costo de cada corrida. Es la defensa contra el
   descuido del 24 de septiembre. Se suma a un tope mensual en la consola de Anthropic. Criterio propio.
8. **Comprobar contra la base de datos, no con un modelo juez**, como ya se hace. En la mayoría de los proyectos el juez es
   la mitad del gasto (CLAUDE.md).
9. **Orden de menor a mayor costo y fallar rápido:** unitarias, grabaciones, evaluación por nodo, `--real`.
10. **Caché de prompts en las corridas `--real`.** Fuente oficial de Anthropic: una lectura de caché cuesta el 10 % de la
    entrada (5 % en Opus 5.5) y el ahorro se apila con otros descuentos; sirve al prompt largo y fijo del enrutador. La caché
    dura 5 minutos por omisión y no verifiqué el mínimo de tokens para que un prompt se pueda cachear.

11. **Lo que dice LangGraph, documentación oficial** (docs.langchain.com/oss/python/langgraph/test y la referencia de
    `langchain-core`): cada nodo del grafo compilado se puede invocar solo, con `graph.nodes["nombre"].invoke(...)`, y
    así se salta el guardado de estado; para probar nodos con modelo sin llamar a la API existe `GenericFakeChatModel`,
    un modelo de mentira con respuestas fijas. Respalda los puntos 1 y 2. Como llamamos al SDK de Anthropic directo y no a
    los modelos de LangChain, ese modelo de mentira no se usa tal cual: hace falta un doble propio con el mismo guion.
12. **Caché de nodos de LangGraph (`CachePolicy`)**, oficial: salta un nodo si sus entradas no cambiaron, con una función
    de clave y una vida útil. No la usaría para las pruebas: es una función del grafo que también correría en producción, y
    nuestra grabación por llamada es más fina y no depende del marco. Criterio propio.
13. **LangSmith** trae un almacenamiento en caché de llamadas al modelo para sus pruebas con pytest; un mensaje del foro de
    LangChain dice que el costo del modelo en las pruebas "se volvía doloroso" y que eso lo resolvió. Confirma que el patrón de
    grabar y reproducir es el corriente, pero es del servicio que decidimos no usar.

**Lo que no haría por ahora: la Batch API.** Es oficial que da 50 % de descuento y que se recomienda para evaluaciones
sin prisa, pero con las cifras de esta conversación (una corrida del enrutador vale unos $0.30) ahorraría centavos y añade un
ejecutor asíncrono que mantener. Los diálogos de varios turnos tampoco caben en lote, porque cada respuesta depende de la anterior.
Reevaluar si el conjunto de evaluación crece a miles de casos.

**Efecto en el presupuesto:** la estimación de $40 a $70 suponía regrabar casos completos. Con grabación por llamada, mi
estimación sin medir es de unos $25 a $45. Es una estimación, no una medición; se mide en el primer corte.

## Latencia (26-sep-2026)
Los nodos de código tardan milisegundos; lo que domina es cada llamada al modelo y la red. Un turno típico cruza una llamada
de enrutamiento (Haiku) y, según el subgrafo, una más; el bot actual ya hace un clasificador y un turno con un modelo
mayor, así que no debería empeorar, pero **no lo he medido**. Lo que dice la documentación oficial de LangGraph (referencia del tipo `Durability`, verificada el 26-sep-2026): hay tres modos, `sync` (los cambios se guardan antes de empezar el siguiente paso), `async` (se guardan mientras corre el siguiente) y `exit` (solo al salir el grafo). La frase de que cada paso "cambia latencia por durabilidad" la vi en un resumen de búsqueda y no en esa página. Lo demás: cada paso
del grafo escribe un punto de guardado y "cambia latencia por durabilidad", con tres modos (`sync`, `async`, `exit`); `exit`
omite los intermedios y sacrifica durabilidad si el servidor se reinicia a media ejecución. La documentación no da cifras
de sobrecarga por nodo. Medidas propuestas, todas criterio mío:
1. En la prueba con Postgres de la fase 0, medir la latencia de un turno completo con cada modo de durabilidad y decidir con datos
   (y comprobar que una pausa guarda su punto también en `exit`: la página oficial que leí no dice cómo interactúan las pausas con el modo, así que sigue sin verificar). La página de persistencia menciona que los puntos de guardado crecen sin límite si no se podan, lo que confirma la necesidad de una política de retención.
2. Tras escribir en la bandeja de salida, despertar el proceso de envío en el acto y dejar el sondeo solo como respaldo,
   para que el reclamo periódico no sume segundos.
3. Presupuesto de latencia por tipo de camino y medido en la traza (propuesta: enrutar en 2 s o menos en el percentil 95; la
   extracción de un PDF será más lenta y se acompañará de un mensaje de recibido). Los números están por medir.

## ¿Es desarrollo guiado por especificaciones (SDD)?
Hoy es **spec-first**: hay especificación escrita antes del código. Fuentes de terceros (Thoughtworks, Microsoft, IBM,
GitHub Spec Kit, Allegro) coinciden en que la especificación es la fuente de verdad, se mantiene viva y se actualiza en cada
cambio, e incluye entradas y salidas, esquemas de datos, casos límite y criterios de éxito verificables. Faltan cuatro cosas
para que sea **spec-anchored** (la especificación queda anclada a pruebas y se mantiene):
1. **Criterios de aceptación verificables por regla.** Las reglas del documento 02 están en prosa; cada una debe tener al menos un
   caso de evaluación, con una tabla regla-caso que muestre las que no tienen ninguno.
2. **Contratos:** esquema del estado, esquemas de entrada y salida de cada nodo de modelo, plantillas de mensaje y modelo de datos.
3. **Plan y tareas por corte**, derivados de la especificación (el documento 18 tiene fases, no tareas por corte).
4. **Proceso:** revisión de la especificación antes del corte y actualización de diagrama y documento como parte de "terminado" (ya
   está en la definición de terminado). Un principio corto de ingeniería (determinismo primero, evaluaciones primero) queda en
   el CLAUDE.md.
**Verificado en el README oficial de GitHub Spec Kit (26-sep-2026):** su flujo son cinco etapas (principios o "constitución", especificación,
plan, tareas, implementación); la especificación lleva historias con criterios de aceptación, requisitos no funcionales, marcas
`[NEEDS CLARIFICATION]` para lo ambiguo y criterios de éxito comprobables; los criterios de aceptación y las pruebas son el mismo artefacto;
las tareas se derivan del plan; y lo aprendido en producción vuelve a la especificación. Eso respalda los puntos 1, 3 y 4. No verifiqué en
ese texto que el plan incluya contratos y modelo de datos (punto 2): es práctica corriente, pero no la cité de ahí. Lo que adoptamos
de Spec Kit: la marca de aclaración, las tareas derivadas del plan y un archivo corto de principios. Lo que no: generar el código
enteramente desde la especificación, porque Spec Kit describe el código como salida regenerable y nosotros la mantenemos anclada, no como fuente única.
Advertencia de las mismas fuentes: hay críticas de que SDD puede volverse un diseño total previo (BDUF); se mitiga con la
especificación ligera y por cortes. Ya llevamos 18 documentos sin código, y más especificación previa rinde poco: falta
el modelo de datos y de ahí a construir.

## API de Anthropic para las franquicias (verificado en la documentación oficial, 26-sep-2026)
Fuentes: platform.claude.com/docs/en/manage-claude/workspaces y /api/rate-limits.
- **Límites de velocidad y de gasto** son de toda la organización y dependen del nivel de uso: Start (tope de gasto mensual de 500 USD),
  Build (1,000 USD) y Scale (200,000 USD). Una organización nueva puede empezar en un nivel de evaluación con límites menores. En Start,
  Haiku 4.5 admite 1,000 solicitudes por minuto y 2 millones de tokens de entrada por minuto; para 20 o 100 franquicias sobra, pero
  hay que confirmar en la consola el nivel real. Los tokens leídos de la caché no cuentan para el límite de entrada en la mayoría de los modelos.
- **Al llegar al tope del nivel, todo el uso de la organización se detiene hasta el día 1 del mes siguiente.** La respuesta es un 429 sin
  encabezado `retry-after`, con el código `enforced_spend_limit_reached`, y reintentar falla. Si el tope lo puso uno mismo, la respuesta es
  un 400 con "You have reached your specified API usage limits" o, si es de un workspace, "...workspace API usage limits". **Consecuencia
  para el diseño:** esos errores no se reintentan; se detectan por su código, se alerta al dueño y el bot responde con un mensaje de
  servicio no disponible. Se suma al manejo de errores del documento 05. Además hay límites de aceleración: subir el tráfico gradualmente.
- **Workspaces:** cada organización tiene un Default Workspace que **no admite límites**; los demás sí, y solo un administrador de la
  organización los crea. Cada uno tiene su llave, su pestaña de límites de velocidad y su pestaña de límites de gasto mensual con alertas,
  y no pueden superar los de la organización. Máximo 100 por organización. La documentación da como uso corriente separar desarrollo,
  preparación y producción. Los usos y costos se consultan por workspace con la API de uso y costos, y las cachés de prompts están
  aisladas por workspace.

Decisiones (propuesta, criterio mío apoyado en lo anterior):
1. **Una sola llave de producción de Voyage, no una por franquicia.** Un workspace por franquicia toparía con el máximo de 100 workspaces
   con nuestra meta de más de 100 franquicias, y no hay ventaja. Tampoco existe atribución por cliente en la API de uso: llega por
   workspace y llave, así que **el gasto por franquicia se mide y se limita en nuestro código**, con un registro de tokens y costo por
   llamada, presupuesto diario y mensual por franquicia, degradación ordenada y alerta al dueño (algo similar hay en `worker/safety.py`).
2. **Dos workspaces: desarrollo y producción.** La documentación menciona también preparación; sin clientes reales no hace falta por ahora.
   Cada uno con su llave y su tope de gasto. El de desarrollo con un tope igual al presupuesto de desarrollo (unos 100 USD, alerta a la mitad).
3. **Un tope de gasto de la organización más bajo que el del nivel** en la página de facturación, como última defensa mientras el uso es bajo.
4. **Límite de velocidad por franquicia también en nuestro código:** el de Anthropic es de toda la organización y una franquicia ruidosa
   podría dejar sin servicio a las demás.
5. La llave que usa hoy el bot probablemente pertenece al Default Workspace, que no admite límites; no lo verifiqué. Hay que crear el workspace y
   cambiar la llave.

## Hecho de cada corte (definición de terminado)
Pruebas unitarias, casos en el conjunto de evaluación con su grabación, `verificar` de nombres y puntos ciegos
verdes, costo por turno medido, diagrama y documento actualizados y el PR revisado.

## Riesgos
1. Pausas dentro de subgrafos con Postgres: sin verificar (la prueba de la fase 0).
2. Esquema y retención de los puntos de guardado de LangGraph en Postgres: la documentación pide políticas de retención
   (documento 05, sección 4).
3. Límites de botones y texto en Twilio, distintos de Meta: sin verificar; se aísla en el adaptador de `enviar`.
4. Capacidad: la memoria del proyecto dice de 1 a 2 horas al día alrededor del trabajo principal (dato de abril, por
   confirmar). Con eso, el alcance manda: por eso las capacidades nuevas son la fase 3 y se pueden recortar.
5. Costo de plantillas de Meta: bajo con las tarifas oficiales (documento 17); falta medir volumen.

## Qué cambia en el diseño por este plan
Nada del flujo. Solo que **consultar puede empezar como una sola llamada con herramientas** y el bucle acotado se añade si una
evaluación lo exige, y que el bot viejo deja de ser un sistema en servicio y pasa a ser código de referencia.
