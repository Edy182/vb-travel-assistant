# Pieza compartida: avisar (borrador, 26-sep-2026)

Diagrama y tablas: artefacto "Pieza avisar". Las decisiones marcadas como propuesta las resolvió Claude por
delegación de Edgar; se pueden revertir. Es el reloj: avisos de pagos, viajes y seguimientos, recordatorios
pedidos (documento 11) y borradores sin respuesta (documento 15). Sin modelo.

## Estructura
Un proceso aparte, cada 5 minutos: `seleccionar_vencidos` → `revisar_vigencia` → `ventana_nocturna` →
`juntar_avisos` → `decidir_destinatarios` → `armar_aviso` → `escribir_outbox` → `marcar_enviado`. Si se llega al
límite de avisos, `preguntar_cierre` en vez de otro aviso. Los tipos de aviso y sus botones están en el artefacto.

## Decisiones (propuesta)
1. **`avisar` no es un paso del grafo.** No necesita modelo ni pausas, y ejecutarlo en el hilo del vendedor
   obligaría a serializar un aviso y un mensaje suyo sobre el mismo hilo. La documentación oficial (documento
   05, secciones 4 y 7) dice que las estrategias de encolado para esto son del servicio de LangSmith, no de la
   librería; con la librería sola lo tendríamos que construir. Es criterio propio; corrige lo que decían las
   secciones 10 y 12 del documento 05.
2. **Las respuestas a un aviso llegan como botones con el id del aviso** y `entender` los manda directo a su
   destino (documento 13, atajos), sin depender del hilo. Para que un texto libre como "ya lo pagó" se entienda,
   `leer_contexto` lee las últimas frases del bot desde la bandeja de salida.
3. **Reloj cada 5 minutos que reclama con `FOR UPDATE SKIP LOCKED`.** Es la cola con reclamo atómico que ya
   existe; el patrón viene de guías de terceros. Los recordatorios pueden pedirse a cualquier hora, y los
   automáticos salen a las 9 am (solicitud 14, regla 7), por eso un solo reloj frecuente.
4. **Idempotencia:** clave única por aviso y fecha, para que un reinicio o dos ticks seguidos no dupliquen.
5. **Tras una caída, se manda solo la etapa de hoy** de los avisos periódicos (7, 3, 1 días), no las perdidas;
   los recordatorios pedidos por una persona sí salen tarde, con aviso de retraso (documento 11). Criterio propio,
   apoyado en guías de terceros sobre programadores.
6. **Siempre plantilla de Meta, sin distinguir la ventana de 24 horas.** Un solo camino de código. Fuente oficial
   de Meta: dentro de una ventana abierta, los mensajes de texto y las plantillas de utilidad son gratis; una
   plantilla fuera de la ventana se cobra. Así que mandar siempre plantilla no cuesta más dentro de la ventana y
   evita dos caminos. **Criterio mío.**
7. **Una plantilla por tipo de aviso** (seis, en la tabla del artefacto), cada una con sus botones. Fuente oficial
   de Meta: una plantilla se revisa en hasta 24 horas, se asigna a una categoría (utilidad, marketing o
   autenticación) y puede pausarse si recibe mala calidad o poca lectura. La categoría cambia el precio; hay que
   redactar como utilidad (informativa) y revisar que Meta no las reclasifique como marketing, en especial el
   seguimiento de cotizaciones.
8. **Juntar avisos en un mensaje** (regla 6) con una sola plantilla de resumen. No verifiqué las reglas de Meta
   sobre saltos de línea y largo dentro de una variable de plantilla; la página oficial que leí no las trata. Si no
   se permiten, el resumen va en una línea con separadores.
9. **Escalar al dueño de la franquicia** solo cuando el pago venció sin registrarse (regla 3); no se copia al
   dueño en los demás avisos.

## Costo
Tarifas de la calculadora oficial de Meta para México en pesos, que Edgar copió el 26-sep-2026 (tarifa vigente desde
el 1 de julio de 2026, nivel de volumen más bajo): **plantilla de utilidad, MX$0.1565; plantilla de marketing,
MX$0.5614.** Edgar las pasó en ese orden y asumo que la primera es utilidad. Solo se cobran fuera de la ventana de
24 horas; dentro, según la página oficial, los mensajes de texto y las plantillas de utilidad son gratis.

Orden de magnitud: mil plantillas de utilidad fuera de la ventana cuestan unos MX$157; el presupuesto de WhatsApp de
`memory/project_v1_costs.md` (unos 20 USD al mes con 20 franquicias) alcanza para unas 2,500 al mes en total. Si Meta
reclasificara una plantilla como marketing, costaría 3.6 veces más (MX$561 por mil). No sé cuántos avisos por mes
habrá; hay que medirlo con las primeras franquicias antes de fijar el precio.

La cifra de 0.0080 USD que daban los blogs coincide con la de utilidad (unos MX$0.157 al tipo de cambio implícito);
la de marketing de los blogs (0.0436 USD) no coincide con la oficial, así que los blogs estaban desactualizados. El punto
de que "desde el 1 de octubre de 2026 dentro de la ventana deja de ser gratis", que dicen varios blogs, sigue sin
confirmarse en la fuente oficial; la calculadora que se leyó no lo indica.

## De dónde sale cada decisión
Oficial: gratuidad dentro de la ventana, revisión, categorías y pausa de plantillas (Meta). Terceros: reclamo con
`SKIP LOCKED` y programadores. Criterio propio: sacar `avisar` del grafo, siempre plantilla, solo la etapa de hoy
tras una caída, y las reglas de escalamiento.

**No verificado:** el cambio del 1 de octubre; reglas de saltos de línea en variables de
plantilla; que Meta no reclasifique los avisos de seguimiento como marketing; cuántos avisos por mes habrá.
