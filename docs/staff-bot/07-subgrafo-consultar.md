# Subgrafo: consultar (borrador, 26-sep-2026)

Solicitudes 4 (consultar datos) y 12 (preguntas generales y consejos de venta). Diagrama y tablas:
artefacto "Subgrafo consultar". Confirmado por Edgar.

## Estructura
- **12, pregunta general:** `responder_general`, un modelo sin herramientas. Respuesta breve, avisa que es
  una recomendación general y nunca inventa cifras. Lo legal, lo fiscal y lo específico de un proveedor no
  se contesta de memoria; se cumple con instrucciones al modelo y casos de eval, no con código (el código
  no puede detectar el tema). Riesgo vigilado con evals.
  **Acotada a ventas de viajes, sin conversación libre** (decisión del 26-sep por la política de WhatsApp
  Business de enero de 2026, que prohíbe los asistentes de propósito general): un tema fuera de ventas y
  viajes recibe una respuesta corta diciendo que el bot no lo cubre, y no hay charla de ida y vuelta. Se
  cumple con instrucciones y casos de eval, y hay que leer los términos oficiales de Meta antes de lanzar.
- **4, sobre datos:** el único bucle tipo agente del bot, acotado. Nodos: `preparar_consulta` (código),
  `agente_consulta` (modelo con 4 herramientas de solo lectura), `ejecutar_herramienta` (recuperación, con
  permisos y máximo 5 filas), `control_de_iteraciones` (código), `cortar`, `pedir_dato` (cuando hay varias
  coincidencias) y `verificar_cifras`.
- Herramientas: `buscar_operaciones`, `resumen_agregado`, `leer_documento`, `consultar_proveedor`.

## Decisiones
1. **Tope de 5 vueltas** del bucle, en un contador dentro del estado que revisa el código, no el modelo.
   Se ajusta con el histograma de vueltas por consulta tras una semana de uso real. Apoyo: guías de
   agentes ReAct en producción (5 a 10 para consultas simples). Cuenta llamadas al modelo, no llamadas de
   herramientas.
2. **Herramientas a la medida con parámetros fijos**, no acceso libre a la base. Permisos en código: la
   franquicia y quién pregunta salen de la sesión, no del modelo; las comisiones de cada persona solo las
   ve ella; identificación y pasaporte nunca se leen.
3. **Requisito de construcción:** las herramientas de consulta usan un **rol de la base de datos de solo
   lectura**, como defensa adicional a los permisos en código.
4. **`verificar_cifras`:** revisa que los montos y fechas de la respuesta aparezcan en los resultados de
   las herramientas; si no, una regeneración. Propuesta de Claude, sin fuente. **Límite conocido (documento 24):**
   protege contra que el modelo invente una cifra, no contra que el documento fuente traiga una cifra falsa a
   propósito; si un PDF de un mayorista miente, la cifra sí aparece en el resultado y pasa la verificación. No
   tiene remedio en código porque el bot no puede saber si un documento externo dice la verdad; el riesgo queda
   acotado porque este subgrafo es de solo lectura.
5. **Modelo del agente:** por decidir con los casos de eval. Hoy corre con Opus y una pregunta llegó a
   costar unos $0.07; se propone probar con Sonnet.

## Reglas de las solicitudes que aplica
- Con más de una coincidencia el bot pregunta cuál, mostrando dos o tres datos para distinguirlas.
- Si el dato no existe, dice "no tengo ese dato" y ofrece pedirlo; nunca lo inventa.
- Las listas muestran máximo 5 y ofrecen ver más.
- Todos ven todas las ventas de la franquicia; las comisiones de cada persona solo las ve ella y el dueño
  ve todas.
