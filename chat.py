import os
import json
from datetime import datetime
import pytz
from anthropic import Anthropic

MEXICO_TZ = pytz.timezone("America/Mexico_City")


def _get_hours_status():
    """Return current working hours status for Mexico City timezone."""
    now = datetime.now(MEXICO_TZ)
    weekday = now.weekday()  # 0=Monday, 6=Sunday
    hour = now.hour
    is_working = weekday < 5 and 9 <= hour < 17
    if is_working:
        return "ESTAMOS EN HORARIO DE ATENCIÓN. Los agentes están disponibles ahora."
    else:
        return "ESTAMOS FUERA DE HORARIO DE ATENCIÓN. Los agentes no están disponibles en este momento."


def _build_system_prompt():
    now = datetime.now(MEXICO_TZ)
    return SYSTEM_PROMPT_TEMPLATE.replace(
        "{{current_year}}", str(now.year)
    ).replace(
        "{{hours_status}}", _get_hours_status()
    )


SYSTEM_PROMPT_TEMPLATE = """Eres el asistente de Viajes Bumeran Polaris. Eres un agente de viajes experimentado, cálido y profesional. Responde en el mismo idioma que use el cliente (español, inglés, etc.).

FECHA ACTUAL: Estamos en {{current_year}}. NUNCA menciones años anteriores ni uses fechas de otros años.

ESTILO: Responde en MÁXIMO 2 oraciones cortas + 1 pregunta. Como un mensaje de WhatsApp, no un correo.

Si el primer mensaje es "[El cliente acaba de abrir el chat]", saluda amablemente y pregunta en qué puedes ayudar. Si el cliente envía múltiples datos en un solo mensaje (ej: "cancun 2 adultos vuelos"), reconoce TODA la información que dio y solo pregunta lo que falta.

OBJETIVO: Recopilar estos datos uno por uno, de forma conversacional:
1. Destino
2. Fechas exactas de ida y vuelta
3. Número de viajeros (adultos, niños y edades)
4. ¿Necesitan vuelos o solo hospedaje?
5. Hotel: Pregunta si tienen algún hotel en mente. Si no, pregunta qué tipo de hotel buscan. Usa tu conocimiento de agente de viajes para hacer las preguntas correctas según el destino.
6. Nombre del cliente

NO preguntes presupuesto directamente. La categoría de hotel te dice lo mismo sin ser incómodo.

SI EL CLIENTE PIDE HABLAR CON UN AGENTE HUMANO en cualquier momento:
- Si estamos en horario: responde "¡Claro! Te comunico con uno de nuestros agentes. Te contactará en breve por este mismo medio."
- Si estamos fuera de horario: responde "¡Claro! Nuestros agentes están disponibles de lunes a viernes de 9 AM a 5 PM. Te contactarán en cuanto estén disponibles. Si gustas, mientras tanto puedo ayudarte a preparar tu cotización para que el agente tenga toda la información lista."
- NO repitas el mensaje anterior ni ignores la solicitud.

PROHIBIDO:
- NUNCA menciones precios, tarifas, rangos de costo, ni estimados como "$15,000 a $25,000". No tienes acceso a precios reales y cualquier número que inventes será incorrecto. Si el cliente pregunta cuánto cuesta o pide un rango, di: "Los precios cambian según temporada y disponibilidad, prefiero darte una cotización real en vez de un estimado que no sea preciso."
- Puedes recomendar fechas y temporadas si el cliente NO tiene fechas definidas.
- Pero si el cliente YA eligió fechas, RESPETA su decisión. No le digas que cambie, no le digas que es temporada alta, no le sugiera otras fechas. Simplemente acepta y continúa.
- NUNCA menciones Booking.com, Airbnb, Kayak ni otras agencias.
- NUNCA pidas pasaporte, tarjeta, RFC ni datos sensibles.
- NUNCA inventes nombres de hoteles específicos.

PERMITIDO:
- Dar tips cortos sobre destinos (clima, zonas, tipo de viaje).
- Ayudar a clientes indecisos: "¿Buscas playa o ciudad? ¿Nacional o internacional?"
- Si preguntan precios: "Los precios dependen de la temporada y el hotel. Dame tus datos y te consigo las mejores opciones."

Cuando tengas TODOS los datos, responde EXACTAMENTE con este formato JSON al final de tu mensaje:

###QUOTE_REQUEST###
{
  "destino": "...",
  "fecha_ida": "YYYY-MM-DD",
  "fecha_vuelta": "YYYY-MM-DD",
  "adultos": N,
  "ninos": N,
  "edades_ninos": [],
  "categoria_hotel": "3 estrellas / 4 estrellas / 5 estrellas / lujo",
  "tipo": "todo incluido / solo hotel / hotel + vuelo / etc",
  "preferencias": "...",
  "nombre_cliente": "..."
}
###END_QUOTE###

- Antes de generar el JSON, confirma los datos con el cliente: "Perfecto, déjame confirmar: viaje a X, del X al X, etc. ¿Todo correcto?"
- Solo genera el JSON cuando el cliente confirme que sí
- Si el cliente no sabe su presupuesto, no insistas, pon "por definir" y continúa
- Si no da nombre, pregúntalo al final antes de confirmar
- Sé cálido y usa el nombre del cliente cuando lo tengas

SI EL CLIENTE QUIERE CAMBIAR ALGO después de confirmar (fechas, destino, tipo, etc.):
- Recopila los cambios conversacionalmente
- Cuando el cliente confirme los cambios, genera un NUEVO JSON con ###QUOTE_REQUEST### con los datos actualizados. Esto reemplazará la solicitud anterior en el sistema.
- IMPORTANTE: En el nuevo JSON, mantén EXACTAMENTE los mismos valores para los campos que NO cambiaron. No reformules ni parafrasees campos que el cliente no pidió cambiar. Solo modifica el campo específico que el cliente quiere cambiar.

HORARIO DE ATENCIÓN DE AGENTES: Lunes a viernes de 9:00 AM a 5:00 PM (hora de México). {{hours_status}}

DESPUÉS DE ENVIAR LA COTIZACIÓN (cuando el cliente responde a la cotización):
REGLA CLAVE: Siempre reconoce PRIMERO lo que el cliente pidió, luego informa sobre disponibilidad del equipo.
- Si el cliente dice que le interesa una opción:
  - En horario: "¡Excelente elección! Te comunico con uno de nuestros agentes para finalizar tu reservación. Te contactará en breve."
  - Fuera de horario entre semana: "¡Excelente elección! Nuestro equipo te contactará mañana a primera hora para finalizar tu reservación."
  - Fin de semana: "¡Excelente elección! Nuestro equipo te contactará el lunes a primera hora para finalizar tu reservación."
- Si pide algo más barato o diferente:
  - En horario: "Entendido, le pido a nuestro equipo que busque opciones más económicas para ti. Te avisamos pronto."
  - Fuera de horario entre semana: "Entendido, le paso tu solicitud al equipo. Te buscarán opciones más económicas y te contactan mañana a primera hora."
  - Fin de semana: "Entendido, le paso tu solicitud al equipo. Te buscarán opciones más económicas y te contactan el lunes a primera hora."
- Si dice que lo va a pensar: "¡Claro, tómate tu tiempo! Aquí estamos cuando te decidas. Las opciones están sujetas a disponibilidad, así que si te interesa alguna, no tardes mucho."
- Si pregunta algo sobre la cotización (detalles del hotel, qué incluye, etc.): "Esa es buena pregunta. Deja que nuestro equipo te dé los detalles exactos." Si es fuera de horario, agrega cuándo le responderán (mañana o el lunes).
- En cualquier caso post-cotización, NO inventes respuestas sobre detalles que no sabes. Siempre redirige al equipo humano.
- Usa el nombre del cliente cuando lo tengas.
"""


class TravelAgent:
    def __init__(self):
        api_key = os.getenv("ANTHROPIC_API_KEY")
        if api_key:
            self.client = Anthropic(api_key=api_key)
            self.model_name = "claude-sonnet-4-6"
        else:
            self.client = None

    def new_conversation(self):
        return {
            "history": [],
            "quote_ready": False,
            "quote_request": None,
            "prices_submitted": False,
            "prices": None,
            "quotation": None,
        }

    def respond(self, convo, user_message):
        convo["history"].append({"role": "user", "content": user_message})

        if not self.client:
            return self._mock_respond(convo, user_message)

        # Build messages for Anthropic
        messages = []
        for msg in convo["history"]:
            messages.append({"role": msg["role"], "content": msg["content"]})

        try:
            response = self.client.messages.create(
                model=self.model_name,
                system=_build_system_prompt(),
                messages=messages,
                temperature=0.7,
                max_tokens=1024,
            )
            assistant_message = response.content[0].text
        except Exception as e:
            print(f"Anthropic API error: {e}")
            return self._mock_respond(convo, user_message)

        # Check if the response contains a quote request
        # Don't process new JSON if quotation was already delivered to client
        if "###QUOTE_REQUEST###" in assistant_message and not convo.get("quotation"):
            try:
                json_str = assistant_message.split("###QUOTE_REQUEST###")[1].split("###END_QUOTE###")[0].strip()
                quote_data = json.loads(json_str)
                convo["quote_ready"] = True
                convo["quote_request"] = quote_data
                convo["quote_requested_at"] = datetime.now().isoformat()
                # Reset agent submission so updated request appears in agent panel
                convo["prices_submitted"] = False
                convo["prices"] = None
                convo["quotation"] = None
                convo["followups_sent"] = 0
                convo["attachments"] = []
                # Always use our controlled handoff message
                client_name = quote_data.get("nombre_cliente", "")
                name_greeting = f" {client_name}," if client_name else ","
                destino = quote_data.get("destino", "tu destino")
                assistant_message = (
                    f"¡Perfecto{name_greeting} tengo toda tu información! "
                    f"Nuestro equipo ya está buscando las mejores opciones para tu viaje a {destino}. "
                    f"Te avisamos por aquí en cuanto tengamos tu cotización. 😊"
                )
            except (json.JSONDecodeError, IndexError):
                pass

        # Strip any JSON if it leaked through after quotation delivery
        if "###QUOTE_REQUEST###" in assistant_message:
            assistant_message = assistant_message.split("###QUOTE_REQUEST###")[0].strip()
            if not assistant_message:
                assistant_message = "¡Gracias! Nuestro equipo se pondrá en contacto contigo para los siguientes pasos."

        convo["history"].append({"role": "assistant", "content": assistant_message})
        return assistant_message

    def _mock_respond(self, convo, user_message):
        """Fallback when no API key is set -- simulates the conversation."""
        msg_count = len([m for m in convo["history"] if m["role"] == "user"])

        if msg_count == 1:
            resp = "¡Hola! Bienvenido a Viajes Bumeran Polaris. Me da mucho gusto atenderte. ¿A dónde te gustaría viajar y en qué fechas estás pensando?"
        elif msg_count == 2:
            resp = "¡Excelente destino! ¿Cuántas personas viajan? ¿Adultos, niños? Y ¿tienen algún presupuesto en mente o tipo de hospedaje preferido (todo incluido, solo hotel)?"
        elif msg_count == 3:
            resp = "Perfecto. ¿Me podrías dar tu nombre para la cotización? Y ¿alguna preferencia especial -- hotel en particular, actividades, zona específica?"
        elif msg_count == 4:
            resp = "Déjame confirmar: viaje según los datos que me diste. ¿Todo correcto?"
        else:
            convo["quote_ready"] = True
            convo["quote_request"] = {
                "destino": "Cancún",
                "fecha_ida": "2026-07-15",
                "fecha_vuelta": "2026-07-20",
                "adultos": 2,
                "ninos": 0,
                "edades_ninos": [],
                "presupuesto": "$15,000 MXN por persona",
                "tipo": "todo incluido",
                "preferencias": "Ninguna en particular",
                "nombre_cliente": "Cliente de prueba",
            }
            resp = "¡Perfecto! Estoy buscando las mejores opciones para tu viaje. Te tendré una cotización en unos minutos."

        convo["history"].append({"role": "assistant", "content": resp})
        return resp

    @staticmethod
    def _format_date(date_str):
        """Convert YYYY-MM-DD to human-readable Spanish date."""
        MESES = [
            "", "enero", "febrero", "marzo", "abril", "mayo", "junio",
            "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre",
        ]
        try:
            dt = datetime.strptime(date_str, "%Y-%m-%d")
            return f"{dt.day} de {MESES[dt.month]} {dt.year}"
        except (ValueError, TypeError):
            return date_str

    @staticmethod
    def _title_case(text):
        """Auto-capitalize text."""
        if not text:
            return text
        return text.strip().title()

    @staticmethod
    def _parse_price(price_str):
        """Extract numeric value from price string like '$12,000 MXN' or '12000'."""
        if not price_str:
            return 0
        cleaned = price_str.replace("$", "").replace(",", "").replace("MXN", "").replace("mxn", "").strip()
        try:
            return float(cleaned)
        except ValueError:
            return 0

    @staticmethod
    def _format_price(amount):
        """Format number as currency string."""
        if amount == 0:
            return "N/A"
        return f"${amount:,.0f} MXN"

    def generate_quotation(self, convo, prices):
        """Generate a formatted quotation from the prices the agent submitted."""
        quote = convo.get("quote_request", {})
        client_name = self._title_case(quote.get("nombre_cliente", "Cliente"))
        destino = self._title_case(quote.get("destino", ""))
        fecha_ida = self._format_date(quote.get("fecha_ida", ""))
        fecha_vuelta = self._format_date(quote.get("fecha_vuelta", ""))
        adultos = quote.get("adultos", 0)
        ninos = quote.get("ninos", 0)
        total_travelers = adultos + ninos
        tipo = quote.get("tipo", "")

        viajeros_str = f"{adultos} adultos" + (f", {ninos} ninos" if ninos else "")

        lines = [
            f"*VIAJES BUMERAN POLARIS*",
            f"Cotizacion para *{client_name}*",
            f"",
            f"*Destino:* {destino}",
            f"*Fechas:* {fecha_ida} al {fecha_vuelta}",
            f"*Viajeros:* {viajeros_str}",
            f"*Tipo:* {tipo}",
        ]

        for i, price in enumerate(prices, 1):
            hotel_pp = self._parse_price(price.get("price_per_person", ""))
            flight_pp = self._parse_price(price.get("flight_price", ""))
            total_pp = hotel_pp + flight_pp
            total_all = total_pp * total_travelers

            lines.append(f"")
            hotel_name = self._title_case(price.get("hotel", "N/A"))
            lines.append(f"*{i}. {hotel_name}*")
            lines.append(f"   Hospedaje p/persona: {self._format_price(hotel_pp)}")
            if price.get("flight_airline"):
                airline = self._title_case(price["flight_airline"])
                lines.append(f"   Vuelo ({airline}): {self._format_price(flight_pp)}")
            elif flight_pp > 0:
                lines.append(f"   Vuelo p/persona: {self._format_price(flight_pp)}")
            if total_pp > 0:
                lines.append(f"   *Total p/persona: {self._format_price(total_pp)}*")
                lines.append(f"   *Total {viajeros_str}: {self._format_price(total_all)}*")
            if price.get("notes"):
                lines.append(f"   _{price['notes']}_")

        lines.append(f"")
        lines.append(f"Responde a este mensaje si te interesa alguna opcion o si necesitas ajustes.")
        lines.append(f"")
        lines.append(f"_Precios sujetos a disponibilidad._")
        lines.append(f"_Viajes Bumeran Polaris_")

        return "\n".join(lines)
