# Subgrafo: pagos (borrador, 26-sep-2026)

Solicitud 9 (apuntar un pago y corregirlo). Diagrama y tablas: artefacto "Subgrafo pagos". Las decisiones
marcadas como propuesta las resolvió Claude por delegación de Edgar; se pueden revertir.

## Estructura
- **Pago nuevo:** `identificar_venta`, `validar_venta`, `interpretar_pago` (modelo), `validar_pago`,
  `ligar_comprobante`, `confirmar_antes_de_escribir` (pieza compartida), `registrar_pago`, `calcular_saldo`.
- **Corregir:** `identificar_abono`, `interpretar_pago` (el dato nuevo), confirmación con antes y después,
  `corregir_pago`, `calcular_saldo`.
- Un solo nodo de modelo. El bot solo registra, no cobra.

## Decisiones (propuesta)
1. **Un pago nuevo siempre pide confirmación** (regla 1), mostrando monto, venta, fecha y el saldo que
   quedaría. Un pago mayor al saldo no se bloquea: la confirmación lo avisa.
2. **El saldo se calcula, no se guarda:** suma de pagos vigentes contra el precio de la venta. Así no se
   desfasa si se corrige un pago. Apoyo: varias guías de terceros sobre libros contables (Formance, Blnk, AxonOps) recomiendan derivar el saldo de los movimientos y no guardarlo; no es fuente oficial y PostgreSQL suma sin problema a este volumen.
3. **Corregir no edita el pago:** el original queda marcado como corregido y se agrega uno nuevo, con
   historial del antes y el después. Apoyo: guías de terceros sobre libros contables (corregir con asiento
   nuevo en lugar de sobrescribir), no una fuente oficial. Borrar un pago no entra por WhatsApp.
4. **Idempotencia** con una restricción única en la base por mensaje (el identificador de Twilio): dos
   reintentos simultáneos no registran dos pagos, y el segundo devuelve el primero.
5. **El comprobante se guarda con el pago, no antes:** si el abono no se confirma, el archivo no queda
   ligado. Se guarda como documento de tipo comprobante de pago.
6. **Control de versión al corregir:** igual que en el documento 08.
7. **Moneda distinta (propuesta, apoyada en guías de contabilidad de terceros: Zoho, QuickBooks, Sage):** el pago
   guarda el monto original con su moneda, el equivalente en la moneda de la venta que dio la persona y, de ahí,
   el tipo de cambio implícito. No se calculan ganancias ni pérdidas cambiarias: el bot solo registra.
8. **Pago mayor al saldo (propuesta, apoyada en guías de cuentas por cobrar de terceros: NetSuite, Sage Intacct):**
   el exceso queda como saldo a favor del cliente; el bot lo muestra como "a favor" y no calcula reembolsos.
   Es lo que ya dice la regla 6 (avisa y pide confirmar).
9. **Dos pausas nunca en el mismo nodo:** la documentación oficial reanuda las pausas de un nodo por orden, así
   que cada pregunta (`pedir_dato`) es su propio nodo.

## Reglas de la solicitud 9 que aplica
Regla 1 confirma siempre; 2 moneda de la venta y, si el pago viene en otra, pregunta el equivalente;
3 propone la fecha de hoy y se corrige en el resumen; 4 comprobante ligado al abono; 5 solo a ventas (a una
cotización responde que primero se convierta; una cancelada no recibe pagos); 6 pago mayor al saldo avisa
y pide confirmar; 7 abono igual (monto, fecha y venta) pregunta si es otro; 8 corregir con confirmación e
historial, borrar no.

## Preguntas resueltas (Edgar delegó la respuesta a Claude, 26-sep-2026)
1. **Saldo en cero: el bot solo lo dice, no cambia la etapa ni marca la venta como pagada.** Mismo principio
   que el saldo derivado (decisión 2): un estado que se deduce de los pagos no se guarda aparte, porque se
   desfasa si un pago se corrige. Si el panel quiere mostrar "pagada", la calcula del saldo. Apoyo: las
   guías de terceros sobre derivar el saldo; el razonamiento de extenderlo al estado es criterio propio.
2. **Se guardan el monto original, su moneda y el equivalente** (decisión 7).
3. **La misma huella de comprobante ya ligada a otro abono de esa venta se suma al aviso de repetido.** Sigue
   siendo una pregunta ("¿es otro abono?", con esa razón por delante) y no un bloqueo: un aviso que detiene el
   trabajo se termina evitando, y las guías de pagos duplicados advierten justo eso (fuentes de terceros).

## De dónde sale cada decisión (búsquedas del 26-sep-2026)
**Documentación oficial de LangChain** (docs.langchain.com/oss/python/langchain/human-in-the-loop): la pausa antes
de una escritura sensible, con decisiones de aprobar, editar o rechazar, y el checkpointer durable. Respalda que
un pago nuevo pida confirmación. Al reanudar, el nodo se repite desde el principio, y por eso `registrar_pago`
va aparte del nodo que pregunta y con clave de idempotencia (ya verificado en el documento 05, sección 4).

**Guías de terceros, no oficiales:**
- Los importes y las reglas se validan en código y no con el modelo, y ante un error de validación se falla
  hacia el lado seguro (CircleCI, Dotzlaw). Respalda `validar_pago` en código y que el modelo solo lea el monto.
- Libros contables: no editar ni borrar, corregir con un movimiento nuevo, y evitar duplicados con una
  restricción única (varios blogs y repos de ejemplo). Respalda la corrección y la idempotencia.

**Criterio propio, sin fuente:** un solo nodo de modelo; que un pago mayor al saldo avise y no bloquee (es tu
regla 6); dejar la etapa sin cambiar cuando el saldo llega a cero.

**Documentación oficial de LangGraph** (docs.langchain.com/oss/python/langgraph/use-subgraphs): las pausas dentro de
un subgrafo suben hasta el grafo principal, y el subgrafo hereda el checkpointer. Cuando el estado del
subgrafo difiere del principal, se invoca dentro de una función de nodo. Respalda que los subgrafos 06 a 10
pregunten desde dentro.

**No verificado:** que reanudar una pausa dentro de un subgrafo funcione bien en nuestro caso (varios
subgrafos, Postgres); va con la prueba del punto 13.1 del documento 05.
