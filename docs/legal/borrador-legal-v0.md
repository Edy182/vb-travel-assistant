# Borrador legal v0 — para revisión de un abogado (NO publicar todavía)

**Qué es esto.** Primer borrador técnico, escrito por un asistente de IA, no por un abogado. No es asesoría legal ni una aprobación. Sirve para que el abogado de Edgar trabaje sobre un texto concreto en lugar de una hoja en blanco. Todo lo que está entre `[CORCHETES]` es un dato que falta o un hecho que hay que confirmar. Las citas de artículos marcadas `[VERIFICAR]` salen de fuentes secundarias y de la ley anterior: la Ley Federal de Protección de Datos Personales en Posesión de los Particulares publicada en el DOF el 20 de marzo de 2025 abrogó la de 2010, y la autoridad pasó del INAI a la Secretaría Anticorrupción y Buen Gobierno.

**Cómo está organizado.** Este producto tiene DOS papeles distintos frente a los datos, y mezclarlos es el error más común:

| Datos | Quién es el responsable | Qué documento lo cubre |
|---|---|---|
| Datos de las personas que usan el panel y el bot (dueños y vendedores: nombre, correo, teléfono, uso) | **El proveedor** (nosotros) | Parte C, Aviso de privacidad |
| Datos de los clientes finales de la franquicia (viajeros: nombre, teléfono, datos del viaje, pagos, documentos) | **La franquicia**; el proveedor es **encargado** | Parte B, Cláusulas de encargo, y Parte E, plantilla de aviso de la franquicia |

Marcadores: `[MARCA]` nombre comercial definitivo (hoy «Voyage», pendiente de cambio); `[PROVEEDOR]` razón social, RFC y domicilio de quien presta el servicio.

---

## Parte A — Términos y condiciones del servicio

**1. Quién presta el servicio.** `[MARCA]` es una plataforma de software como servicio operada por `[PROVEEDOR]` (el «Proveedor»). El servicio se ofrece a agencias de viajes y franquicias (el «Cliente») para registrar cotizaciones, ventas, pagos, documentos y recordatorios, con un asistente de inteligencia artificial al que sus usuarios escriben por WhatsApp.

**2. Independencia.** El servicio es una herramienta tecnológica independiente. No forma parte del sistema, manuales ni programas de ninguna franquiciante o marca de viajes, y el Proveedor no tiene relación con ellas. El Cliente es el único responsable de verificar que el uso de herramientas de terceros es compatible con su contrato de franquicia y con las condiciones de sus proveedores (hoteleros, mayoristas, portales). `[ABOGADO: revisar el contrato de franquicia del Cliente tipo; esta cláusula protege al Proveedor si una franquiciante se queja.]`

**3. Cuenta y usuarios.** El Cliente designa a uno o más dueños y a sus vendedores. Cada persona usa su propio acceso. El Cliente responde de lo que hagan sus usuarios y debe avisar al Proveedor si alguien deja de pertenecer a su equipo.

**4. Precio y pago.** `[PRECIO]` mensual, por franquicia, `[MONEDA]`, `[IVA]`. Se factura `[FRECUENCIA]` con `[CFDI]`. El Proveedor puede cambiar el precio con `[30]` días de aviso; si el Cliente no acepta, puede cancelar sin penalización. `[ABOGADO/CONTADOR: forma de cobro, facturación, impuestos.]`

**5. Qué hace y qué no hace el asistente.** El asistente propone, y la persona confirma: nada importante se guarda sin que la persona lo apruebe, y los datos son del Cliente. Aun así el asistente se equivoca a veces. El Cliente reconoce que debe revisar lo que confirma (montos, fechas, nombres) antes de usarlo con un viajero o un proveedor. El asistente no da asesoría legal, fiscal ni financiera, no cobra ni procesa pagos, y no reserva por sí mismo.

**6. Uso de inteligencia artificial.** Para entender mensajes y documentos, el servicio envía el contenido que el usuario manda al asistente a proveedores de modelos de IA `[CONFIRMAR: Anthropic; indicar si hay otros]`. El Proveedor no usa el contenido del Cliente para entrenar modelos propios `[CONFIRMAR]` y contrata con proveedores que `[CONFIRMAR: no entrenan con datos de la API]`.

**7. Datos del Cliente.** El Cliente conserva la titularidad de sus datos y los de sus viajeros. El Proveedor los trata solo para prestar el servicio, conforme a la Parte B. Al terminar el contrato, el Cliente puede pedir una exportación y después el Proveedor los borra en `[PLAZO]` días, salvo lo que la ley obligue a conservar.

**8. Uso aceptable.** Prohibido: usar el servicio para fines ilícitos, intentar acceder a datos de otra franquicia, introducir contenido malicioso, revender el acceso, o usar credenciales de proveedores que el Cliente no tenga derecho a usar.

**9. Disponibilidad y soporte.** El Proveedor busca `[OBJETIVO]` de disponibilidad pero no garantiza servicio ininterrumpido. El servicio depende de terceros (WhatsApp/Meta, Twilio, proveedores de nube y de IA); sus fallos no son responsabilidad del Proveedor. Soporte por `[CANAL]` en `[HORARIO]`.

**10. Responsabilidad.** El Proveedor no responde por pérdidas indirectas, de ventas o de utilidades, ni por decisiones del Cliente basadas en sugerencias del asistente. Su responsabilidad total se limita a lo pagado por el Cliente en los `[3/12]` meses previos. `[ABOGADO: validar que el límite sea exigible en México y no choque con dolo o disposiciones de consumidor, si aplicara.]`

**11. Propiedad intelectual.** El software, el nombre `[MARCA]` y los prompts son del Proveedor. El Cliente recibe un derecho de uso limitado, no exclusivo e intransferible mientras dure la suscripción.

**12. Terminación.** Cualquiera puede terminar con `[30]` días de aviso. El Proveedor puede suspender de inmediato por incumplimiento grave o riesgo de seguridad.

**13. Ley y tribunales.** Leyes de los Estados Unidos Mexicanos; tribunales de `[CIUDAD]`. `[ABOGADO]`

**14. Cambios.** Si estos términos cambian de forma material, se avisa con `[15]` días y el uso posterior implica aceptación. Se guarda la versión y fecha aceptadas por cada usuario `[REQUIERE CAMBIO DE BASE DE DATOS: pedir autorización antes de construirlo]`.

---

## Parte B — Cláusulas de encargo de datos (anexo al contrato)

Base: el Reglamento de la ley anterior exigía que la relación responsable-encargado conste en cláusulas contractuales (art. 51) y fijaba obligaciones del encargado (art. 50) `[VERIFICAR contra la ley de 2025 y su reglamento vigente]`.

**B1. Roles.** El Cliente es el **responsable** de los datos personales de sus viajeros. El Proveedor es **encargado**: los trata por cuenta y bajo instrucciones del Cliente.

**B2. Objeto y datos.** Tratamiento necesario para prestar el servicio. Categorías: identificación y contacto (nombre, teléfono), datos del viaje (destino, fechas, acompañantes, edades de menores si el usuario los escribe), datos económicos (precios, pagos, comisiones), mensajes de WhatsApp y su transcripción, y documentos que el usuario sube (itinerarios, vouchers, comprobantes, documentos de identidad como pasaportes). `[CONFIRMAR categorías contra el sistema.]` El bot guarda los documentos de identidad pero no los lee. Si el usuario escribe datos sensibles (por ejemplo salud o alergias de un viajero), el Cliente es responsable de contar con el consentimiento que corresponda `[ABOGADO: criterio sobre datos de menores y datos sensibles incidentales.]`

**B3. Instrucciones.** El Proveedor trata los datos solo conforme a las instrucciones documentadas del Cliente (este contrato y el uso normal del servicio) y no los usa para fines propios, de publicidad ni para entrenar modelos.

**B4. Confidencialidad.** Todo el personal del Proveedor con acceso está obligado a confidencialidad.

**B5. Seguridad.** Medidas administrativas, técnicas y físicas razonables: separación de datos por franquicia, acceso por usuario, cifrado en tránsito, acceso restringido a producción `[CONFIRMAR lista real de medidas]`.

**B6. Subencargados.** El Cliente autoriza a: `[CONFIRMAR LISTA]` WhatsApp/Meta y Twilio (mensajería), Anthropic (modelo de IA) `[y OpenAI si se usa para audio]`, Railway (hospedaje) y Vercel (panel) `[y Stripe si cobra por ahí]`. El Proveedor formaliza obligaciones equivalentes con cada uno y avisa cambios con `[15]` días. Varios están fuera de México: es **transferencia o remisión internacional** `[ABOGADO: si es remisión a un encargado, o transferencia que requiera algo más, y qué debe decir el aviso]`.

**B7. Derechos ARCO.** Si un viajero ejerce acceso, rectificación, cancelación u oposición ante el Proveedor, este se lo comunica al Cliente en `[3]` días hábiles. El Cliente responde. El Proveedor ayuda con exportación, corrección o borrado.

**B8. Vulneraciones.** El Proveedor avisa al Cliente sin demora injustificada, y a más tardar en `[72]` horas desde que la conozca, con lo que sepa (qué datos, cuándo, qué se hizo). `[ABOGADO: plazos y contenido que exija la ley de 2025.]`

**B9. Terminación.** Al terminar, el Proveedor devuelve o borra los datos a elección del Cliente, y borra copias en `[PLAZO]`, salvo obligación legal.

**B10. Auditoría.** El Cliente puede pedir por escrito evidencia razonable de cumplimiento, una vez al año.

**B11. Acceso de soporte del Proveedor (el «monitor»).** El Cliente autoriza que administradores designados del Proveedor lean conversaciones y registros del Cliente **solo** para soporte técnico, diagnóstico de fallos y mejora de la calidad del servicio, que no los compartan fuera del Proveedor, y que cada acceso a una conversación quede registrado con quién, cuándo y de qué persona. `[Ver Parte D.]`

---

## Parte C — Aviso de privacidad de la plataforma (para dueños y vendedores)

**Responsable.** `[PROVEEDOR]`, con domicilio en `[DOMICILIO]`, correo `[CORREO DE PRIVACIDAD]`.

**Datos que tratamos de ti.** Nombre, correo, teléfono de WhatsApp, rol (dueño o vendedor), franquicia a la que perteneces, tus mensajes al asistente y sus respuestas, registros técnicos de uso y de errores, y la fecha y versión de los términos que aceptaste. No pedimos datos sensibles.

**Para qué (necesarias).** Crear y proteger tu cuenta, que el asistente funcione, atender soporte, seguridad y prevención de abuso, cobrar y facturar a tu franquicia.
**Para qué (secundarias, con opción de oposición).** Mejorar el servicio con métricas agregadas. `[Si no habrá secundarias, quitar esta línea.]`

**Quién más ve estos datos.** El dueño de tu franquicia ve en el panel las cotizaciones, ventas, pagos y recordatorios que registras, y recibe avisos de los recordatorios que te asigna (así funciona la herramienta de trabajo). `[CONFIRMAR: hoy el dueño de la franquicia no ve tus conversaciones con el asistente, solo el administrador del Proveedor.]` Administradores del Proveedor pueden abrir tus conversaciones con el asistente para soporte y calidad, con registro de cada acceso (Parte D). Proveedores tecnológicos que operan el servicio (lista en B6), algunos fuera de México.

**Tus derechos.** Acceso, rectificación, cancelación y oposición, y revocar tu consentimiento: escribe a `[CORREO]`. Respondemos en `[20]` días hábiles `[VERIFICAR plazo vigente]`. Si consideras que se vulneraron tus derechos puedes acudir a la Secretaría Anticorrupción y Buen Gobierno.

**Cambios.** Publicamos la versión nueva y la fecha en este documento; si cambia una finalidad, te avisamos antes.

**Menores.** El servicio no está dirigido a menores de edad.

---

## Parte D — Política del monitor de conversaciones (interna, y resumen para el aviso)

**Propósito único.** Soporte técnico, diagnóstico de fallos y calidad del asistente.

**Quién.** Solo administradores del Proveedor designados por escrito (hoy: `[NOMBRES]`). Ningún otro usuario ni franquicia ve conversaciones de otra.

**Registro.** Cada apertura de una conversación guarda quién, cuándo y de qué persona de qué franquicia. `[REQUIERE CAMBIO: hoy no existe este registro; pedir autorización antes de construirlo.]`

**Mínimo necesario.** La vista por defecto muestra métricas (cuántos mensajes, cuántos fallos) y solo se abre el texto de una conversación cuando hay un fallo que diagnosticar o una solicitud de soporte. `[DECISIÓN DE PRODUCTO.]`

**Conservación.** Las conversaciones se conservan `[PLAZO]` y después se borran. `[CONFIRMAR lo que hace hoy la limpieza de la base.]`

**Qué no se hace.** No se usan para evaluar a las personas ni se comparten con la franquicia como informe de desempeño sin que el dueño de la franquicia lo pida. `[DECISIÓN DE NEGOCIO: ¿el dueño de la franquicia puede ver las conversaciones de sus vendedores? Hoy el panel no lo permite; confirmar.]`

**Empleados.** La franquicia, como patrón, debe incluir en su aviso para empleados que las conversaciones con el asistente, que es una herramienta de trabajo, pueden revisarse por el dueño y por el Proveedor para soporte, y que la supervisión debe ser proporcional. Se entrega a la franquicia un párrafo modelo.

---

## Parte E — Plantilla de aviso de privacidad de la franquicia a sus viajeros (corto)

«`[NOMBRE DE LA FRANQUICIA]`, con domicilio en `[DOMICILIO]`, es responsable del tratamiento de tus datos personales. Los usamos para cotizarte, venderte y administrar tu viaje, atender pagos y darte seguimiento. Nos apoyamos en el software `[MARCA]` para registrar tus datos y mensajes, y este usa proveedores tecnológicos que pueden estar fuera de México. Tus datos pueden compartirse con los proveedores de tu viaje (hoteles, aerolíneas, mayoristas) solo para cumplir tu reserva. Si viajas con menores, los datos de ellos los damos a conocer con tu autorización como madre, padre o tutor. Para ejercer tus derechos ARCO escribe a `[CORREO DE LA FRANQUICIA]`. Aviso completo en `[URL]`.»

---

## Parte F — Revisión crítica (lo que un abogado debe resolver antes de publicar)

1. **Quién es el Proveedor.** Persona física o SAS, razón social, RFC y domicilio. Sin esto no hay contrato ni aviso válidos. Hoy los documentos dicen «Voyage AI».
2. **El nombre.** «Voyage» está descartado y su búsqueda en el IMPI no dejó resultado guardado. Los documentos usan `[MARCA]` para poder cambiarlo en un solo lugar.
3. **Ley y reglamento vigentes.** Confirmar qué artículos y plazos de la ley de 2025 aplican a encargados, avisos y vulneraciones. Este borrador cita la anterior.
4. **Transferencias internacionales.** Anthropic, Twilio, Meta, Railway, Vercel: ¿remisión a encargado o transferencia?, ¿qué debe decir el aviso?
5. **Menores y datos sensibles incidentales.** Los vendedores escriben edades de niños y a veces alergias o salud.
6. **El contrato de franquicia del Cliente.** La cláusula 2 traslada el riesgo, pero conviene leer el contrato real de una franquiciante tipo.
7. **Monitor.** El registro de accesos y el propósito declarado son requisito mío, no del abogado, pero el abogado debe decir si basta con declararlo o hace falta consentimiento de la franquicia.
8. **Límite de responsabilidad e IA.** Que el límite sea exigible y que el aviso sobre errores del asistente sea suficiente.
9. **Cobro y facturación.** Entidad que cobra, CFDI, IVA.
10. **Lo que falta construir** (no se hace sin autorización de Edgar): casilla de aceptación en el primer ingreso con versión y fecha guardadas; registro de accesos al monitor; reescribir `/privacy` y `/terms`, que hoy describen un producto anterior.
