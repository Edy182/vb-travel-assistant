# Regresión del registro de ventas

Son tres conjuntos, porque son tres cosas que se rompen por separado: lo que
el modelo **entiende del material** (`run.py`), lo que entiende de **lo que le
contesta el vendedor** (`clasificador.py`), y lo que pasa **a lo largo de la
conversación completa** (`conversacion.py`).

El tercero es el que faltaba, y es donde estaban casi todos los bugs. Durante
dos días el único que probaba el camino de confirmar → preguntar → contestar
→ corregir → registrar fue Edgar, escribiendo por WhatsApp. Cada turno suyo
era la primera vez que ese camino corría.

# 1. Extracción — `run.py`

## Para qué

Durante los dos primeros días del CRM el prompt se corrigió a partir de una
observación cada vez: *"marcó mal el proveedor"*, se ajusta; *"puso la fecha
de llegada en vez de la de salida"*, se ajusta. Eso arregla el caso que
tienes delante y no dice nada del resto — se corrige A y se rompe B sin que
nadie se entere.

Este conjunto contesta la única pregunta que hay que responder antes de
aceptar un cambio de prompt o de modelo: **¿mejoró o empeoró, en todo lo que
ya sabíamos?**

```
venv/Scripts/python.exe evals/crm/run.py
```

Cuesta alrededor de medio dólar y tarda un minuto. Córrelo antes de subir
cualquier cambio a `crm/extraction.py` o a los prompts.

## De dónde salen los casos

**Los de `casos.json`** son material guardado en `casos/` con la respuesta
correcta anotada a mano. Cubren los cuatro caminos de entrada: un PDF de
cotización, una captura de pantalla, una conversación exportada y un enlace
público que arma su contenido con JavaScript.

**Los reales**, con `--reales`, son las extracciones que los vendedores ya
confirmaron en producción. Ahí la verdad de referencia no la escribió nadie a
propósito: es lo que el vendedor dejó después de revisar. Ese conjunto crece
solo conforme se usa el producto, y es el que de verdad representa el
trabajo real.

```
venv/Scripts/python.exe evals/crm/run.py --reales
venv/Scripts/python.exe evals/crm/run.py --caso enlace_cotizacion_hoteldo
```

## Cómo se mide

No es aprobado o reprobado. Es tasa de error **por campo**, separando dos
clases:

- **Fondo** — dinero, fechas, viajeros, cliente, destino, hotel. Equivocarse
  aquí cambia lo que dice la venta.
- **Forma** — categoría, qué incluye, ciudad de salida, proveedor. El mismo
  dato escrito distinto.

La cifra que encabeza el reporte es el porcentaje de casos sin ningún error
de fondo. Un 60% de discrepancia en la ciudad de salida porque escribe
"Ciudad de México" donde el caso dice "AICM" no es un problema de calidad; un
10% en el precio sí lo es.

En los campos de forma se acepta que una respuesta contenga a la otra:
"Guadalajara" y "GDL" son la misma ciudad, y exigir literalidad ahí genera
ruido que tapa los errores de verdad.

## Agregar un caso

Cuando algo salga mal en producción, ese caso entra aquí. Pon el archivo en
`casos/`, agrega la entrada en `casos.json` con lo que debería salir, y
corre el runner.

En `esperado` se escriben **solo los campos que el material realmente
contiene**. Lo que no está no se evalúa: exigirle un dato que no existe
castigaría al modelo por no inventarlo, que es justo lo contrario de lo que
queremos.

Si un caso no debe producir ninguna advertencia de campo incierto, márcalo
con `"sin_advertencias": true`.

## Lo que ya encontró

En su primera corrida, este runner falló el caso del enlace devolviendo todo
vacío. No era el modelo: el runner llamaba a la extracción directo y se
saltaba la cascada del navegador que sí corre en producción. Estaba midiendo
un camino que no era el del producto — que es exactamente la clase de error
que un conjunto de regresión existe para destapar.

# 2. Clasificador de intención — `clasificador.py`

```
venv/Scripts/python.exe evals/crm/clasificador.py
venv/Scripts/python.exe evals/crm/clasificador.py --veces 3
```

Corre en Haiku con mensajes de una línea: son centésimas de dólar y medio
minuto, así que cuesta menos correrlo que decidir si vale la pena. Córrelo
antes de tocar el enrutado de `crm/whatsapp_flow.py`.

Aquí sí es aprobado o reprobado, y el runner devuelve código 1 si algo falla.
La diferencia con la extracción es que no hay grados: "confirmar" cuando el
vendedor quiso corregir no es una imprecisión, es una venta mal registrada.

`--veces` repite cada caso. El modelo no es determinista y un caso que
acierta una vez de tres está roto igual; sirve para ver cuáles son frágiles
antes de darlos por buenos.

## De dónde salió

De un fallo en producción el 23 de septiembre de 2026. El clasificador recibía
el mensaje solo, sin el resumen ni la pregunta que lo provocó, y así no se
puede acertar: `15,988.00 USD` a secas no significa nada. Salía "otro" —el bot
repetía el mismo resumen sin corregir— y `15,988 usd` salía "confirmar", que
habría registrado la venta con el precio viejo sin avisar.

Lo que faltaba era contexto, no inteligencia: con el resumen y la última
frase del bot delante, el mismo Haiku clasifica los dieciocho casos bien, tres
veces seguidas.


# 3. Conversación completa — `conversacion.py`

```
venv/Scripts/python.exe evals/crm/conversacion.py
venv/Scripts/python.exe evals/crm/conversacion.py --origen real
venv/Scripts/python.exe evals/crm/conversacion.py --caso comision_sin_nombrar -v
```

**Correrla entera cuesta ~$0.70 con el turno en Opus 5.5, y el runner te lo
dice en pantalla al terminar.** Mientras iteras usa `--caso <id>` o
`--origen real`; la suite completa, una vez antes de mergear. El día que se
escribió esto se fueron seis dólares en corridas de verificación, casi todas
innecesarias.

Diálogos de varios turnos contra el flujo de verdad, los modelos de verdad y
el tenant de pruebas. Nada de simulacros: los fallos vivían justo en la
juntura entre entender y ejecutar, y un simulacro no la toca. Tarda dos
minutos y cuesta unos centavos, porque son mensajes de una línea.

## Qué se afirma

**El estado, no la prosa.** El bot redacta distinto cada vez y exigirle una
frase literal haría la prueba frágil por la razón equivocada. Se afirma qué
quedó en el borrador (`campos`), qué no debía moverse (`sin_tocar`), si se
registró la venta (`registrada`) y qué reja se disparó (`pide`).

`pide` se detecta con frases que son **nuestras**, no del modelo: *"Antes de
registrarla: no encontré"*, *"Esa venta ya está registrada"*, *"Puedes
subirlo aquí"*. Están escritas a mano en el código, así que compararlas es
estable aunque el resumen de al lado cambie de redacción.

## Las dos mitades

**`real`** — pasó en producción, copiado textual del historial de WhatsApp.
Estos no pueden fallar nunca: cada uno es un bug que ya le costó tiempo a un
vendedor. `"Precio"` a secas, `"2 mil usd"` tras la pregunta de la comisión,
`"Link"`, el zip repetido, los dos vouchers de Gisela.

**`sintetico`** — escritos a partir del catálogo de fallas que la
investigación de diálogo orientado a tarea (MultiWOZ, Schema-Guided Dialogue)
identificó para el relleno de campos con confirmación. No se le pidió a un
modelo "inventa conversaciones" — eso produce vendedores educados que dicen
"el precio son 45,000". Se tomó cada modo de falla conocido y se escribió un
caso hostil contra nuestro esquema: responder de más, responder de menos,
corregir lo ya corregido, negar sin dar el reemplazo, unidad implícita,
confirmar con reservas, cambiar de tema a media confirmación.

Un caso sintético que falla es **una hipótesis**, no un bug: se revisa antes
de tocar código. Uno real que falla es una regresión y se arregla.

## Lo que ya encontró

En su primera corrida destapó que `"Precio"` después de *"dime qué está mal"*
se clasificaba como `otro` **una de cada cinco veces**, y en esa una el bot
repetía el mismo resumen sin hacer nada — por fuera, idéntico a ignorar al
vendedor. Nunca se pudo reproducir a mano porque no falla siempre.

También destapó un bug en sí misma: los casos no se limpiaban entre sí, así
que la venta de uno disparaba el aviso de duplicado en el siguiente.
