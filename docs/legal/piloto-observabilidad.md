# Piloto: observabilidad con Langfuse (borrador, 2026-10-16)

Borrador para revisión de un abogado. Lo técnico está en `docs/staff-bot/45-observability.md`.

## 1. Cláusula de aceptación para los términos del piloto

> **Revisión de conversaciones durante el piloto.** Para detectar y corregir fallas del asistente, durante el piloto guardamos las conversaciones entre tu equipo y el asistente (los mensajes que envían y las respuestas que reciben) en una herramienta de observabilidad, Langfuse, con servidores en Estados Unidos, que trabaja por cuenta nuestra. Antes de guardarlas se ocultan automáticamente los teléfonos, los números de cuenta y los correos; **los nombres y los montos no se ocultan**. Se conservan 30 días, las revisa únicamente el equipo de [NOMBRE DEL PROVEEDOR] y no se usan para ningún otro fin. Puedes pedir en cualquier momento que tu agencia quede fuera: en ese caso solo guardamos datos técnicos (tiempos, costos y errores), sin el texto de los mensajes. Al aceptar el piloto aceptas esta condición.

**Para el abogado, dos puntos por confirmar antes de usarla:** (a) que «no se usan para ningún otro fin» sea cierto frente a lo que establecen los términos de Langfuse y de Anthropic (no está verificado que ninguno entrene con estos datos), y (b) si el envío a Langfuse es una **remisión a un encargado** (no requiere consentimiento, sí contrato y aviso) o una **transferencia** según la ley de 2025.

## 2. Línea del aviso de privacidad
Ya está en la página borrador (`frontend/src/app/privacy/page.tsx`, rama `feature/privacy-notice-page`, PR #499): nombra a Langfuse como herramienta de observabilidad en EE. UU. y, de paso, a **Google** (transcribe las notas de voz), que en el borrador anterior faltaba aunque ya está en producción. La frase sobre el «registro de quién abrió la conversación» del panel de monitoreo **no aplica a Langfuse** (el plan gratuito no tiene registro de accesos): la página lo dice. Falta la razón social de Langfuse.

## 3. Antes de agregar una franquicia a `LANGFUSE_CONTENT_TENANTS`
1. La franquicia aceptó la cláusula (guardar el documento o el mensaje con la fecha).
2. El aviso de privacidad ya está publicado con Langfuse y Google nombrados.
3. En la cuenta de Langfuse está aceptado su acuerdo de procesamiento de datos (DPA); el plan gratuito lo incluye según su página de precios.
4. Solo entonces: agregar su id de tenant a `LANGFUSE_CONTENT_TENANTS` en `staff-bot-worker`. Sin ese paso, la franquicia envía solo datos técnicos.

## 4. Si una franquicia pide salir
Quitar su id de `LANGFUSE_CONTENT_TENANTS` (efecto inmediato en los mensajes nuevos) y borrar sus trazas en Langfuse; el plan gratuito de todos modos las oculta a los 30 días.
