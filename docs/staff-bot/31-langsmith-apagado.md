# LangSmith envuelto, apagado por default (28-sep-2026)

Documento 21, corte 0, tarea 7b. Ejecuta la propuesta del documento 23 ("diseñar para poder prenderlo, no
prenderlo ya"). Código en `staff_bot_v2/modelo.py`.

## Qué hace, en una frase
Los tres clientes de proveedor (`AdaptadorAnthropic`, `AdaptadorOpenAI`, `AdaptadorGoogle`) se envuelven SIEMPRE
con `wrap_anthropic`/`wrap_openai`/`wrap_gemini` de `langsmith`. Lo que prende o apaga que de verdad manden algo
a LangSmith es la variable de entorno `LANGSMITH_TRACING` — no hay que tocar este archivo el día que se quiera
medir, tal como pedía el documento 23.

## Verificado, no solo leído: el envoltorio es inofensivo apagado
`langsmith.utils.tracing_is_enabled()` revisa `LANGSMITH_TRACING`/`LANGSMITH_TRACING_V2` y da `False` si no están
puestas — sin eso, el código que manda la traza nunca corre. Se probó con las tres llamadas reales del documento
29, ahora con el envoltorio puesto y sin la variable: **los tres proveedores dieron exactamente el mismo
resultado que antes de envolver.** No es una inferencia de la documentación, es la misma prueba repetida con y
sin el envoltorio.

## Bug real encontrado al envolver de verdad, no en la documentación
`langsmith` 0.14.1 (la versión más reciente publicada) envuelve `client.completions.create` sin comprobar que
exista. `anthropic` 1.8.0 ya no trae esa API vieja ("Text Completions") — `wrap_anthropic(cliente)` truena con
`AttributeError: 'Anthropic' object has no attribute 'completions'` al construir, siempre, tenga o no
`LANGSMITH_TRACING` puesta.

**Parche mínimo:** antes de envolver, si el cliente no tiene `.completions`, se le pone uno de mentiras
(`_SinCompletions`, que solo lanza `NotImplementedError` si alguien lo llama — nunca pasa, nada en este proyecto
usa esa API). `wrap_anthropic` lo envuelve sin tronar y sigue de largo. Probado: construye limpio, y una llamada
real de verdad por `client.messages.create` sigue funcionando idéntico.

`test_adaptadores_se_construyen_con_langsmith_envuelto_sin_llamar_a_nadie` (staff_bot_v2/tests/test_modelo.py,
$0) deja esto como prueba de regresión: si una versión futura de `langsmith` o `anthropic` vuelve a romper esta
combinación, se entera aquí, sin tener que llamar a nadie de verdad para descubrirlo.

## `wrap_gemini` está en beta, según la propia librería
`langsmith` emite `LangSmithBetaWarning` al usarlo. Se usa igual — es lo único que ofrece la documentación
oficial para este proveedor, y de cualquier forma no manda nada mientras `LANGSMITH_TRACING` siga apagada.

## Lo que sigue sin resolver (ya estaba anotado en el documento 23, no es nuevo aquí)
Privacidad: una traza de este bot lleva nombres de clientes, teléfonos y a veces el texto de un itinerario, y
LangSmith en la nube la guarda fuera de la infraestructura propia. No se revisa aquí — se revisa antes de
activar `LANGSMITH_TRACING` con datos reales de clientes, no antes (documento 23, punto 4).

## De dónde sale
Oficial: el código fuente instalado de `langsmith` (`langsmith/wrappers/_anthropic.py`,
`langsmith/utils.py::tracing_is_enabled`) y el de `anthropic` 1.8.0, leídos directo, no supuestos. El bug de
`completions` y su parche salen de la llamada real que tronó, no de una guía.
