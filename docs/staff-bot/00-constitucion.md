# Constitución del staff bot v2

Reglas no negociables, sacadas de decisiones ya tomadas en los documentos 01 a 24. No es diseño nuevo: es la lista corta
contra la que se compara cualquier código o decisión nueva antes de aceptarla. Si algo que se va a programar contradice
una de estas líneas, no se programa así: se avisa primero.

## Principios de ingeniería
1. **Código antes que modelo.** Las reglas fijas (obligatorios, permisos, límites, horarios) se aplican en código.
   El modelo decide solo donde de verdad hace falta juicio (documento 05, §10; documento 20).
2. **Confirmar antes de escribir.** Todo lo que toca dinero, plazos, o anula algo, pasa por
   `confirmar_antes_de_escribir` antes de tocar la base (documento 14).
3. **Nunca inventar.** Un dato que no aparece en el material queda vacío; el bot pregunta, no adivina
   (guardrail 4, documento 04).
4. **Idempotencia por construcción, no por promesa.** Toda escritura lleva una clave única verificable en la base
   (`clave`, `sid`, huella de contenido), no solo la intención de no duplicar (documentos 05, 09, 10, 16, 19).
5. **Una sola fuente por cada vocabulario.** Un valor de lista cerrada (estatus, tipo de documento, motivo) se
   define una vez en los contratos (documento 20, sección 0) y todo lo demás lo cita; nunca se copia dos veces
   (lección de `crm/vocabulario.py`, documento 20).
6. **Aislamiento por franquicia siempre en código, nunca en el modelo.** `tenant_id` y `vendedor_id` salen de la
   sesión; ningún nodo de modelo los decide (documento 20; RLS como segunda reja, documento 19).
7. **Contenido de terceros es dato, no instrucción.** Lo que dice un cliente, un documento o una página se lee con
   un esquema fijo y nunca se concatena al prompt de `entender`; una liga solo se abre si el vendedor la manda
   directo (documento 24, guardrail 9).
8. **Lo que se puede calcular no se guarda.** Saldos, etapas de aviso, "pagada": se derivan, no se persisten
   (documento 10, decisión 2; documento 19).
9. **Reversible por defecto.** Nada se borra; se marca como borrado, cancelado o corregido, con historial del
   antes y el después (documentos 08, 10, 12, 19).

## Cómo se trabaja (para no desviarse sin avisar)
10. **Cada corte cita sus reglas.** El PR que implementa un corte dice, en su descripción, qué identificadores de
    la tabla regla-caso (`evals/staff_v2/reglas.json`) cierra, y cada uno debe tener caso completo antes de
    fusionar (documento 21, "Hecho de cada corte").
11. **El código cita la regla que cumple.** Una validación o una reja lleva un comentario corto con el
    identificador de la regla (por ejemplo `# REG-02: proveedor del directorio obligatorio en una venta`), para
    que se pueda verificar el código contra el documento sin adivinar.
12. **Toda desviación se declara, nunca se hace en silencio.** Si al programar un corte resulta mejor apartarse de
    lo escrito, el PR lo dice explícito, con la palabra **DESVIACIÓN** en su descripción, qué documento cambia y
    por qué, y el documento se actualiza en el mismo PR, no después.
13. **Lo no decidido se marca, no se decide solo.** Un punto sin resolver se escribe como
    `[NEEDS CLARIFICATION]` en el documento correspondiente en vez de resolverse con un supuesto silencioso
    (convención de Spec Kit, ya en uso desde el documento 19).
14. **Ningún corte se da por terminado sin sus pruebas.** La definición de "terminado" del documento 21 aplica
    siempre: reglas del corte con caso completo, `sin_nombres_rotos.py` y `sin_puntos_ciegos.py` en verde, costo
    medido, documento y diagrama al día.

## Qué no cubre esto
No repite el diseño (eso vive en los documentos 01 a 24) ni el plan (documento 18 y 21). Si esta lista y un
documento se contradicen, se avisa a Edgar; no se asume cuál manda.
