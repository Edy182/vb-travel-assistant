# Observabilidad: ¿integrar LangSmith a futuro? (borrador, 27-sep-2026)

Responde a la pregunta de Edgar: si conviene desarrollar pensando en integrar LangSmith más adelante, cuando haya más franquicias. Actualiza la decisión "no se usa LangSmith por ahora" del documento 05 (sección 5) y del documento 18 (punto 4)
con un umbral numérico y un patrón concreto para no cerrar la puerta. Las decisiones marcadas como propuesta las resolvió Claude por delegación de Edgar; se pueden revertir.

## Qué es LangSmith, en una frase
Es el servicio de LangChain para ver, en una consola, cada llamada al modelo que hizo el bot: qué se le mandó, qué contestó, cuánto tardó y cuánto costó. Es observabilidad de producción, no el grafo (eso es LangGraph, ya decidido) ni las
pruebas antes de lanzar (eso son las evaluaciones del documento 18). Es un servicio aparte, con su propio costo y su propia política de datos.

## Lo que dice la documentación oficial
- **Funciona con el SDK de Anthropic directo, sin LangChain.** El envoltorio `wrap_anthropic` (Python) envuelve el cliente de `anthropic` en una sola línea y no exige los modelos de LangChain: `client = wrap_anthropic(anthropic.Anthropic())`.
  Coincide con la decisión de la sección C del documento 22 (SDK directo dentro de los nodos).
- **Se prende y se apaga con una variable de entorno** (`LANGSMITH_TRACING`), sin tocar el código una vez que el envoltorio está puesto.
- **Precios (langchain.com/pricing):** el plan gratuito ("Developer") incluye hasta 5,000 trazas base al mes por organización, y después se cobra por uso; el plan Plus cuesta 39 dólares por asiento al mes con 10,000 trazas incluidas.
  Autoalojarlo (para que los datos no salgan de nuestra infraestructura) es una función de Enterprise, con precio a la medida.
- **Anthropic, en su guía oficial de evaluaciones ("Demystifying evals for AI agents"):** distingue las evaluaciones automatizadas, que corren antes de lanzar y en cada cambio, de la vigilancia en producción, que "entra después del lanzamiento
  para detectar desviaciones y fallas del mundo real que las evaluaciones no anticipan". Recomienda combinar las dos, no elegir una. LangSmith cae en la segunda categoría.

## Por qué "sin LangSmith por ahora" seguía siendo la decisión correcta, con la razón puesta a prueba
El documento 05 lo justificaba con el costo mensual del asiento frente al presupuesto total. Con la cuenta de trazas queda una razón más precisa. Con los datos de tus trazas reales del 23 al 26 de septiembre, unos 22 turnos al día entre
2 personas y unos 3 pasos de modelo por turno (`enrutador`, más el nodo del subgrafo, más a veces uno de extracción), salen del orden de 33 trazas por persona al día, o unas 1,000 al mes por persona. **Con 3 personas por franquicia, una sola
franquicia activa agotaría el plan gratuito de 5,000 trazas en menos de dos meses**, y con 2 o 3 franquicias lo agotaría el primer mes. Es una cuenta con muy pocos datos y hecha por mí; sirve para saber el orden de magnitud, no para presupuestar.

## El punto que hay que resolver antes de mandar cualquier dato: privacidad
LangSmith en la nube guarda las trazas en la infraestructura de LangChain, fuera de la nuestra. Una traza de este bot lleva nombres de clientes, teléfonos y a veces el texto de un itinerario. Es el mismo punto sin resolver que ya está anotado
en el documento 22 para los proveedores de modelo (qué exige la ley mexicana de protección de datos para mandar datos de clientes a un tercero en Estados Unidos, y qué dice el contrato de tratamiento de datos del proveedor). No lo revisé aquí
tampoco. Autoalojar LangSmith evita mandar los datos a su nube, pero es una función de Enterprise, a precio y trámite propios.

## Propuesta: diseñar para poder prenderlo, no prenderlo ya
1. **No activar LangSmith ahora.** Ya existe una traza propia (documento 05, tabla `traza`) que cuesta cero y no manda nada a un tercero; el uso hoy es de dos personas y no justifica ni el gasto ni el riesgo de privacidad sin resolver.
2. **Sí dejar la puerta abierta desde el corte 0**, con costo casi nulo: la interfaz mínima para llamar al modelo (documento 22) envuelve el cliente de cada proveedor con `wrap_anthropic` (o su equivalente) **detrás de una bandera apagada por
   defecto** (`LANGSMITH_TRACING=false`). El día que se quiera medir, se prende la bandera y se da de alta la cuenta, sin tocar el código de los nodos. Es una propuesta mía, no una recomendación de la documentación, que no habla de cuándo adoptarlo.
3. **Revisar la decisión cuando ocurra lo primero de esto:** el conteo real de llamadas al modelo (que ya guarda `gasto_llm`) se acerque a las 5,000 al mes, o haya 3 o más franquicias activas, o se necesite algo que la tabla `traza` no da bien
   por sí sola: paneles, alertas automáticas o comparar la latencia entre franquicias. Hasta entonces, la tabla `traza` y las evaluaciones (documento 18) cubren lo que hace falta, tal como recomienda la guía de Anthropic para esta etapa.
4. **Antes de activarlo con datos reales de clientes**, resolver el punto de privacidad de arriba, igual que para cualquier proveedor de modelo.

## De dónde sale
Oficial: LangSmith y su envoltorio de Anthropic, su tabla de precios, la guía de evaluaciones de Anthropic. Criterio propio: la cuenta de trazas por franquicia (con muy pocos datos), el umbral de revisión y el diseño con bandera apagada.
**No verificado:** el precio por traza fuera de los planes (la página solo dice "pago por uso"); los requisitos de privacidad para datos de clientes mexicanos.
