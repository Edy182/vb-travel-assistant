# Subgrafo: pagos (borrador, 26-sep-2026)

Solicitud 9 (apuntar un pago y corregirlo). Diagrama y tablas: artefacto "Subgrafo pagos". Las decisiones
marcadas como propuesta esperan la confirmación de Edgar.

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
   desfasa si se corrige un pago. Apoyo: guías de terceros sobre libros de pagos.
3. **Corregir no edita el pago:** el original queda marcado como corregido y se agrega uno nuevo, con
   historial del antes y el después. Apoyo: guías de terceros sobre libros contables (corregir con asiento
   nuevo en lugar de sobrescribir), no una fuente oficial. Borrar un pago no entra por WhatsApp.
4. **Idempotencia** con una restricción única en la base por mensaje (el identificador de Twilio): dos
   reintentos simultáneos no registran dos pagos, y el segundo devuelve el primero.
5. **El comprobante se guarda con el pago, no antes:** si el abono no se confirma, el archivo no queda
   ligado. Se guarda como documento de tipo comprobante de pago.
6. **Control de versión al corregir:** igual que en el documento 08.

## Reglas de la solicitud 9 que aplica
Regla 1 confirma siempre; 2 moneda de la venta y, si el pago viene en otra, pregunta el equivalente;
3 propone la fecha de hoy y se corrige en el resumen; 4 comprobante ligado al abono; 5 solo a ventas (a una
cotización responde que primero se convierta; una cancelada no recibe pagos); 6 pago mayor al saldo avisa
y pide confirmar; 7 abono igual (monto, fecha y venta) pregunta si es otro; 8 corregir con confirmación e
historial, borrar no.

## Preguntas para Edgar
1. Cuando el saldo llega a cero, ¿la venta se marca como pagada o el bot solo lo dice? Las reglas no lo
   definen; propuesta: solo lo dice, sin cambiar la etapa.
2. Si el pago viene en otra moneda, ¿el equivalente que se pregunta queda guardado junto con el monto
   original? Propuesta: sí, los dos, para poder revisar el tipo de cambio que se usó.
