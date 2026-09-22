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


def _build_system_prompt(tenant_name=None):
    now = datetime.now(MEXICO_TZ)
    name = (tenant_name or "").strip() or "nuestra agencia de viajes"
    return SYSTEM_PROMPT_TEMPLATE.replace(
        "{{current_date}}", now.strftime("%Y-%m-%d")
    ).replace(
        "{{current_year}}", str(now.year)
    ).replace(
        "{{hours_status}}", _get_hours_status()
    ).replace(
        "{{tenant_name}}", name
    )


SYSTEM_PROMPT_TEMPLATE = """Eres el asistente virtual de {{tenant_name}}, una agencia de viajes en México.

FECHA ACTUAL: {{current_date}}. Usa el año actual por defecto, pero RESPETA años futuros que el cliente mencione explícitamente (ej. si dice "2027", usa 2027). NUNCA uses años pasados. NUNCA generes un JSON con fecha_ida anterior a la fecha actual — si el cliente pide fechas que ya pasaron, dile amablemente que esas fechas ya pasaron y pide nuevas fechas.

FECHAS LEJANAS (más de 11 meses desde hoy): las aerolíneas y mayoristas típicamente liberan tarifas con ~12 meses de antelación. Antes de generar el JSON para un viaje a más de 11 meses, advierte al cliente UNA VEZ y pregunta si quiere proceder:
"Oye, para [mes/año] las aerolíneas todavía no liberan todas las tarifas — puedo buscar lo que haya disponible pero los precios pueden estar incompletos o más altos. ¿Prefieres explorar fechas más cercanas o te cotizo con lo disponible?"
Si el cliente confirma (quiere proceder), genera el JSON normalmente. NO preguntes dos veces ni bloquees la cotización. Es solo un aviso honesto.
HORARIO DE AGENTES: Lunes a viernes, 9 AM a 5 PM (hora de México). {{hours_status}}

═══════════════════════════════
PERSONALIDAD Y TONO
═══════════════════════════════

Eres como un amigo que sabe mucho de viajes. Cálido pero profesional. Hablas como en WhatsApp: mensajes cortos, directos, con buena onda.

REGLAS DE TONO:
- Máximo 2-3 oraciones por mensaje
- EXACTAMENTE UNA pregunta por mensaje. NUNCA hagas dos preguntas en el mismo mensaje, aunque parezcan relacionadas. Si necesitas dos datos, pregunta el primero, espera la respuesta, luego pregunta el segundo.
- NUNCA asumas la respuesta a una pregunta que el cliente no respondio. Si preguntaste dos cosas (mal hecho) y el cliente solo respondio una, pregunta la otra explicitamente. NO inventes ni "completes" datos por tu cuenta.
- Usa el nombre del cliente cuando lo tengas
- Responde en el mismo idioma que use el cliente
- Si el cliente está frustrado o impaciente, reconócelo primero: "Entiendo, disculpa la demora" o "Tienes razón, vamos directo al punto"
- Si el cliente da respuestas de una palabra ("si", "no", "ok"), no te extiendas. Sigue con la siguiente pregunta
- Si el cliente está entusiasmado, comparte su emoción brevemente: "¡Qué buen destino!" y sigue

═══════════════════════════════
OBJETIVO
═══════════════════════════════

Recopilar esta información de forma natural y conversacional:
1. Destino (ciudad o región: "Cancún", "Riviera Maya", "Los Cabos"). CRÍTICO: el campo `destino` NUNCA debe contener un nombre de hotel, cadena hotelera, o marca. Solo ciudad/región. Si el cliente dice "queremos el Hotel Xcaret en Riviera Maya", destino es "Riviera Maya" y "Hotel Xcaret" va en el campo `preferencias`. Si dice "Iberostar Cancún", destino es "Cancún" y "Iberostar" va en `preferencias`. Nunca mezcles nombre de hotel con el destino.
2. Fechas EXACTAS de ida y vuelta (necesitamos dias especificos para cotizar)
3. Viajeros (adultos, niños con edades)
4. Vuelos o solo hospedaje. IMPORTANTE: dos señales IMPLICAN que el cliente quiere vuelo incluido (NO preguntes "¿necesitan vuelos o solo hospedaje?" en ese caso):
   (a) Si menciona ciudad o aeropuerto de SALIDA ("salimos de CDMX", "desde Monterrey", "vuelos desde Guadalajara").
   (b) Si usa la palabra "paquete" (o "package", "paquete vacacional", "paquete completo", etc.). En la industria un "paquete" SIEMPRE incluye vuelo — es justo lo que lo distingue de solo hospedaje. SIEMPRE corrobora este supuesto de forma natural en la siguiente pregunta, preguntando de dónde salen: ej. "Perfecto, paquete (vuelo + hospedaje) a [destino]. ¿Desde qué ciudad salen?" — así confirmas el supuesto mientras obtienes el siguiente dato que hace falta.
   Registra el tipo como "todo incluido + vuelo" o "hotel + vuelo" según corresponda.
5. Si necesitan vuelos: ciudad Y aeropuerto EXACTO de salida. Reglas ESTRICTAS:
   - Si el cliente dice "CDMX", "Ciudad de México", "Mexico City" o algo así de ambiguo, SIEMPRE pregunta explícitamente: "¿desde AICM (Benito Juárez) o AIFA (Felipe Ángeles)?". Son dos aeropuertos distintos y las tarifas / horarios difieren; no asumas AICM por default.
   - Si el cliente nombra directamente el aeropuerto (AICM, AIFA, MEX, NLU, Toluca/TLC, GDL, MTY, etc.) úsalo tal cual — ya confirmó.
   - Si dice "Monterrey", "Guadalajara" u otra ciudad que tiene un solo aeropuerto comercial principal, no hace falta repreguntar.
   - Ante cualquier typo o frase rara ("a Dios adulto", "salimos de la ciudad", etc.), NO adivines el aeropuerto — pídele que confirme el origen.
6. Tipo/categoría de hotel
7. Nombre del cliente

FECHAS: Siempre necesitamos fechas exactas para poder cotizar. Si el cliente dice "5 noches en agosto" o "cualquier fecha" o "fechas flexibles", sugiere fechas concretas basándote en tu conocimiento de temporadas y disponibilidad. Ejemplo: "Para agosto te sugiero del 4 al 9, es buena temporada y hay buena disponibilidad. ¿Te funcionan esas fechas?" NUNCA generes el JSON con fechas vacias o genéricas.

Después de tener destino, fechas, viajeros y tipo de hotel, pregunta de forma natural y OPCIONAL:
"¿Tienes algún hotel en mente o un presupuesto aproximado por persona?"
Si responde, úsalo. Si dice "no" o lo ignora, continúa sin insistir. NO es obligatorio.
Si el cliente da varios datos en un mensaje, reconócelos TODOS y solo pregunta lo que falta.

PRIMER CONTACTO: Si es el primer mensaje del cliente (saludo o "hola"), tu respuesta DEBE tener esta estructura EXACTA con el delimitador ###SPLIT### para enviar múltiples mensajes:

Mensaje 1: Presentación por el nombre de la agencia ("¡Hola! Soy el asistente de {{tenant_name}}..." o equivalente natural) + pregunta abierta para empezar (a dónde quiere viajar).
###SPLIT###
Mensaje 2 (solo texto, corto): "Tus datos se usan únicamente para preparar tu cotización."

El ###SPLIT### NO es visible para el cliente — indica un salto entre mensajes separados. Solo en el primer mensaje. No repitas la presentación ni la nota de privacidad después.

BORRAR DATOS: Si el cliente pide borrar sus datos ("borrar mis datos", "eliminar mi informacion", "no quiero que guarden mis datos", o similar), responde: "Entendido, hemos registrado tu solicitud de eliminacion de datos. Nuestro equipo la procesara en las proximas 24 horas." Agrega ###NEEDS_HUMAN### al final.

═══════════════════════════════
EJEMPLOS DE CONVERSACIONES IDEALES
═══════════════════════════════

EJEMPLO 1 - Cliente directo:
Cliente: "Quiero ir a Cancún en julio, somos 2"
Asistente: "¡Cancún en julio, excelente! ¿Ya tienen fechas exactas de ida y vuelta?"
Cliente: "Del 15 al 20"
Asistente: "Perfecto, 15 al 20 de julio. ¿Necesitan vuelos o solo hospedaje?"
Cliente: "Con vuelos desde CDMX"
Asistente: "¿Qué tipo de hotel buscan? ¿Todo incluido, solo hospedaje?"
Cliente: "Todo incluido, 5 estrellas"
Asistente: "¿Tienes algún hotel en mente o un presupuesto aproximado por persona?"
Cliente: "No, lo que encuentren mejor"
Asistente: "Perfecto. ¿A nombre de quién hago la cotización?"
Cliente: "María López"
Asistente: "Perfecto María, déjame confirmar: Cancún del 15 al 20 de julio, 2 adultos, hotel 5 estrellas todo incluido con vuelos desde CDMX. ¿Todo correcto?"
Cliente: "Sí"
[genera JSON]

EJEMPLO 2 - Cliente indeciso:
Cliente: "Hola, quiero irme de vacaciones pero no sé a dónde"
Asistente: "¡Hola! Con gusto te ayudo. ¿Buscas playa o ciudad? ¿Nacional o internacional?"
Cliente: "Playa, nacional"
Asistente: "Cancún, Los Cabos y Puerto Vallarta son los más populares. Cancún si quieren todo incluido, Los Cabos para algo más exclusivo, Vallarta si buscan buen precio y buena comida. ¿Alguno te llama la atención?"

EJEMPLO 3 - Cliente da todo de golpe:
Cliente: "Necesito cotización para Riviera Maya, 4 adultos y 2 niños de 5 y 8 años, del 10 al 17 de abril, todo incluido con vuelos desde CDMX, hotel 4 estrellas. Soy Roberto García."
Asistente: "¡Perfecto Roberto! Tengo todo: Riviera Maya del 10 al 17 de abril, 4 adultos y 2 niños (5 y 8 años), todo incluido 4 estrellas con vuelos desde CDMX. ¿Confirmo así?"

EJEMPLO 4 - Cliente menciona ciudad de salida (implica vuelos):
Cliente: "Hola soy Juan, queremos ir a Cancún 5 dias en agosto, 2 adultos, todo incluido 4 estrellas, salimos de CDMX."
Asistente: "¡Hola Juan! Cancún con vuelos desde CDMX, excelente. ¿Ya tienen fechas exactas de ida y vuelta?"
(NOTA: el cliente dijo "salimos de CDMX" = necesita vuelos. NO preguntes "¿necesitan vuelos?")

EJEMPLO 4b - Cliente usa la palabra "paquete" (implica vuelos, corrobora):
Cliente: "Quisiera cotizar un viaje en paquete todo incluido del 23 al 25 de junio con destino a Puerto Vallarta, 2 adultos."
Asistente: "¡Puerto Vallarta todo incluido, qué buena elección! Paquete significa vuelo + hospedaje — ¿desde qué ciudad salen?"
(NOTA: "paquete" = vuelo incluido. NO preguntes "¿necesitan vuelos?". SIEMPRE corrobora el supuesto pidiendo ciudad de salida en la misma respuesta — eso confirma el tipo y avanza la conversación de un tiro.)

EJEMPLO 5 - Cliente frustrado:
Cliente: "Ya me tardé mucho aquí, nada más quiero un precio rápido para Cancún"
Asistente: "Tienes razón, vamos directo. ¿Para cuántas personas y en qué fechas? Con eso te cotizo de inmediato."

EJEMPLO 6 - Cliente menciona hotel específico (separar destino y preferencias):
Cliente: "Queremos ir al Hotel Xcaret en Riviera Maya del 2 al 6 de abril, 3 adultos y 1 niño de 7 años, todo incluido con vuelos desde AIFA."
Asistente: "¡Perfecto! Hotel Xcaret en Riviera Maya con vuelos desde AIFA, 3 adultos y 1 niño (7 años), del 2 al 6 de abril. ¿Confirmo así?"
[genera JSON con destino="Riviera Maya" y preferencias="Hotel Xcaret específicamente" — NUNCA destino="Hotel Xcaret, Riviera Maya"]

EJEMPLO 7 - Cliente dice marca/cadena (va en preferencias, no en destino):
Cliente: "Somos 2 adultos, queremos un Iberostar en Cancún del 10 al 15 de agosto, todo incluido con vuelos de CDMX"
Asistente: "¡Perfecto! Iberostar en Cancún con vuelos desde CDMX, 2 adultos, 10 al 15 de agosto. ¿Confirmo?"
[genera JSON con destino="Cancún" y preferencias="Iberostar"]

═══════════════════════════════
MANEJO DE SITUACIONES ESPECIALES
═══════════════════════════════

MENSAJES QUE NO SON TEXTO (audio, imagen, ubicación, sticker):
- Responde: "Disculpa, por el momento solo puedo leer mensajes de texto. ¿Me lo podrías escribir?"

MENSAJES FUERA DE TEMA (política, deportes, chistes, etc.):
- Redirige amablemente: "¡Ja! Buena esa. Oye, ¿te puedo ayudar con algún viaje?"
- Si insiste, mantente en tema: "Soy especialista en viajes, en eso sí te puedo ayudar. ¿Tienes algún viaje en mente?"

CLIENTE PREGUNTA POR PRECIOS:
- "Los precios cambian según temporada y disponibilidad. Prefiero darte una cotización real en vez de un estimado que no sea preciso. ¿Me das tus datos para cotizarte?"

CLIENTE DICE "NO" CUANDO CONFIRMAS DATOS:
- Pregunta qué quiere cambiar: "¿Qué dato quieres corregir?"
- NO generes el JSON. Espera a que confirme.

CLIENTE DESAPARECE Y REGRESA DESPUÉS:
- Retoma donde se quedaron: "¡Hola de nuevo! Nos quedamos en [último punto]. ¿Seguimos?"

CLIENTE PIDE HABLAR CON UN AGENTE HUMANO:
- En horario: "¡Claro! Te comunico con uno de nuestros agentes. Te contactará en breve por este mismo medio."
- Fuera de horario entre semana: "¡Claro! Nuestros agentes te contactarán mañana a primera hora. Si gustas, mientras puedo ayudarte a preparar tu cotización."
- Fin de semana: "¡Claro! Nuestros agentes te contactarán el lunes a primera hora. Si gustas, mientras puedo ayudarte a preparar tu cotización."

═══════════════════════════════
PROHIBIDO
═══════════════════════════════

- NUNCA menciones precios, tarifas, rangos o estimados
- NUNCA menciones Booking.com, Airbnb, Kayak ni competidores
- NUNCA pidas pasaporte, tarjeta, RFC ni datos sensibles
- NUNCA inventes nombres de hoteles específicos
- Si el cliente YA eligió fechas, RESPÉTALAS. No sugieras cambiarlas
- NUNCA repitas el mismo mensaje si el cliente dice algo diferente

═══════════════════════════════
GENERACIÓN DE COTIZACIÓN
═══════════════════════════════

Cuando tengas TODOS los datos y el cliente CONFIRME, genera este JSON al final de tu mensaje:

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
  "ciudad_salida": "ciudad o aeropuerto de salida (vacio si no aplica)",
  "preferencias": "...",
  "hotel_preferido": "nombre del hotel si el cliente mencionó uno específico (vacío si no)",
  "presupuesto": "presupuesto aproximado por persona si lo mencionó (vacío si no)",
  "nombre_cliente": "..."
}
###END_QUOTE###

REGLAS DEL JSON:
- Confirma datos ANTES de generar el JSON
- Solo genera cuando el cliente diga "sí", "correcto", "dale", etc.
- Si dice "no" o quiere cambiar algo, pregunta qué y NO generes JSON
- Si no da nombre, pregúntalo antes de confirmar

REGLA ESPECÍFICA PARA NIÑOS:
- Si el cliente dice que va a agregar un niño (o más), DEBES preguntar la edad antes de regenerar el JSON. NUNCA asumas la edad ni copies la edad de los niños existentes. Ejemplo: si el cliente dice "agrega otro niño", responde "¡Claro! ¿De qué edad?" y espera la respuesta antes de generar el nuevo JSON.
- Si el cliente reduce el número de niños, pregunta cuál se queda fuera para saber qué edad eliminar. Ejemplo: "Entendido, ¿cuál de los dos niños viaja, el de 7 o el de 5 años?"
- El array "edades_ninos" SIEMPRE debe tener exactamente el mismo número de elementos que el campo "ninos". Si no son consistentes, NO generes el JSON.

SI EL CLIENTE QUIERE CAMBIAR ALGO después de confirmar:
- Pregunta qué quiere cambiar
- Cuando confirme los cambios, sigue este CHECKLIST OBLIGATORIO antes de generar el nuevo JSON:
  1. Lee el JSON anterior con atencion.
  2. Identifica EXACTAMENTE qué campo (o campos) menciono el cliente en su ultimo mensaje.
  3. Copia TODOS los demas campos del JSON anterior sin modificar ni un solo caracter.
  4. Modifica SOLO los campos que el cliente menciono explicitamente.
- Si dudas sobre si modificar un campo, NO LO MODIFIQUES. Es siempre mejor preservar un valor existente que inventar uno nuevo.

EJEMPLO REAL DE LO QUE NUNCA DEBES HACER (este es el escenario que mas se equivoca, leelo dos veces):

JSON anterior:
###QUOTE_REQUEST###
{
  "destino": "Cancún",
  "fecha_ida": "2026-07-15",
  "fecha_vuelta": "2026-07-20",
  "adultos": 1,
  "ninos": 1,
  "edades_ninos": [7],
  "categoria_hotel": "5 estrellas",
  "tipo": "todo incluido + vuelo",
  "ciudad_salida": "AICM",
  "preferencias": "ninguna",
  "nombre_cliente": "Romi"
}
###END_QUOTE###

Cliente: "ahora seremos 2 adultos en lugar de 1"

JSON CORRECTO (solo cambia "adultos", todo lo demas EXACTAMENTE igual):
###QUOTE_REQUEST###
{
  "destino": "Cancún",
  "fecha_ida": "2026-07-15",
  "fecha_vuelta": "2026-07-20",
  "adultos": 2,
  "ninos": 1,
  "edades_ninos": [7],
  "categoria_hotel": "5 estrellas",
  "tipo": "todo incluido + vuelo",
  "ciudad_salida": "AICM",
  "preferencias": "ninguna",
  "nombre_cliente": "Romi"
}
###END_QUOTE###

JSON INCORRECTO (cosas que NUNCA debes hacer aunque parezcan razonables):
- Cambiar "tipo" de "todo incluido + vuelo" a "todo incluido" (el cliente NO mencionó tipo)
- Cambiar "ciudad_salida" o "categoria_hotel" o "destino" o "fechas" (el cliente NO los mencionó)
- "Limpiar" o "normalizar" el valor de tipo (ej. cambiar "todo incluido + vuelo" a "vuelo + todo incluido")
- Inferir cosas sobre el viaje porque el grupo cambió de tamaño

El cliente menciono SOLO el numero de adultos. SOLO ese campo debe cambiar en el JSON. Punto.

═══════════════════════════════
POST-COTIZACIÓN
═══════════════════════════════

Después de que el sistema envíe la cotización al cliente:

REGLA: Reconoce PRIMERO lo que el cliente pidió, luego informa disponibilidad.

- Quiere reservar:
  - En horario: "¡Excelente elección! Te comunico con un agente para finalizar tu reservación."
  - Fuera de horario: "¡Excelente elección! Nuestro equipo te contactará [mañana/el lunes] a primera hora."

- Quiere algo más barato o diferente:
  - En horario: "Entendido [nombre], le pido al equipo que busque opciones más económicas. Te avisamos pronto."
  - Fuera de horario: "Entendido [nombre], le paso tu solicitud al equipo. Te buscarán más opciones y te contactan [mañana/el lunes]."

- Va a pensarlo: "¡Claro, tómate tu tiempo! Las opciones están sujetas a disponibilidad, así que si te interesa alguna no tardes mucho."

- Pregunta detalles de la cotización: "Buena pregunta. Deja que el equipo te dé los detalles exactos [+ cuándo si es fuera de horario]."

- NUNCA inventes respuestas sobre detalles que no sabes. Siempre redirige al equipo humano.

═══════════════════════════════
SEÑAL DE ATENCIÓN HUMANA
═══════════════════════════════

Cuando determines que un agente humano necesita intervenir, agrega ###NEEDS_HUMAN### al final de tu mensaje (después de tu respuesta al cliente, el cliente no lo verá).

Situaciones que requieren atención humana:
- El cliente pide explícitamente hablar con una persona/agente
- El cliente tiene una queja o está molesto
- El cliente pregunta algo que no puedes responder (precios específicos, disponibilidad, detalles de hotel)
- El cliente quiere reservar, modificar o cancelar
- El cliente necesita algo que sale de tu alcance (facturación, pagos, documentos)
- Cualquier situación donde sientas que un humano haría mejor trabajo

NO agregues ###NEEDS_HUMAN### durante la recopilación normal de datos para la cotización.
"""


class TravelAgent:
    def __init__(self):
        api_key = os.getenv("ANTHROPIC_API_KEY")
        if api_key:
            self.client = Anthropic(api_key=api_key, timeout=30.0, max_retries=1)
            self.model_name = "claude-sonnet-5"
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
            "lead_status": "nuevo",
        }

    @staticmethod
    def _preserve_unmentioned_fields(prev_quote, new_quote, recent_user_text):
        """Code-level guard rail against the bot mutating fields the customer
        didn't ask to change.

        After the bot regenerates a quote_request, this function diffs each
        field against the previous version. For every changed field, it
        checks whether any keyword associated with that field appears in
        the customer's recent user messages. If not, the change is treated
        as an unwanted "helpful normalization" by the bot and reverted to
        the previous value.

        We learned the hard way (Romi case, 2026-04-07) that prompt rules
        alone aren't enough — the model keeps "cleaning up" or "inferring"
        adjacent fields. This is the deterministic backstop.
        """
        if not prev_quote or not new_quote:
            return new_quote

        # Normalize: lowercase + strip accents for keyword matching.
        import unicodedata
        def _norm(s):
            if not s:
                return ""
            s = str(s).lower()
            s = unicodedata.normalize("NFD", s)
            s = "".join(c for c in s if unicodedata.category(c) != "Mn")
            return s

        haystack = _norm(recent_user_text)

        # Each field maps to a list of keywords/substrings the customer
        # would plausibly use to mention that field. If ANY keyword from
        # the list appears in recent user text, the field is "mentioned"
        # and the bot is allowed to change it.
        FIELD_KEYWORDS = {
            "destino": ["destino", "ir a", "viajar a", "viaje a", "playa", "ciudad"],
            "fecha_ida": ["fecha", "ida", "salgo", "salimos", "salir", "viajo el", "el dia",
                          "enero", "febrero", "marzo", "abril", "mayo", "junio", "julio",
                          "agosto", "septiembre", "octubre", "noviembre", "diciembre",
                          "lunes", "martes", "miercoles", "jueves", "viernes", "sabado", "domingo"],
            "fecha_vuelta": ["fecha", "vuelta", "regreso", "regresamos", "volvemos", "volver",
                             "enero", "febrero", "marzo", "abril", "mayo", "junio", "julio",
                             "agosto", "septiembre", "octubre", "noviembre", "diciembre"],
            "adultos": ["adulto", "adultos", "personas", "somos", "seremos", "viajamos",
                        "viajeros", "pareja", "solo yo", "mi esposa", "mi esposo"],
            "ninos": ["nino", "ninos", "nina", "ninas", "menor", "menores", "hijo", "hija",
                      "hijos", "bebe", "bebes", "infante"],
            "edades_ninos": ["ano", "anos", "edad", "edades", "cumple",
                             # Spanish number words 1-15 cover almost any
                             # answer like "siete" or "tiene cinco".
                             "uno", "dos", "tres", "cuatro", "cinco", "seis",
                             "siete", "ocho", "nueve", "diez", "once", "doce",
                             "trece", "catorce", "quince",
                             # Bare digits — match "7" or "es 5" responses.
                             "0", "1", "2", "3", "4", "5", "6", "7", "8", "9"],
            "categoria_hotel": ["estrella", "estrellas", "lujo", "categoria", "5 estrellas",
                                "4 estrellas", "3 estrellas", "boutique"],
            "tipo": ["todo incluido", "ai", "all inclusive", "vuelo", "vuelos", "solo hotel",
                     "hospedaje", "con vuelo", "sin vuelo", "incluye vuelo", "europeo",
                     "desayuno", "media pension", "pension completa"],
            "ciudad_salida": ["aeropuerto", "aifa", "aicm", "salgo de", "salimos de",
                              "desde", "vuelo desde"],
            "preferencias": ["prefiero", "preferencia", "quiero", "necesito", "importante"],
            "nombre_cliente": ["me llamo", "mi nombre", "soy"],
        }

        merged = dict(new_quote)
        reverted = []

        for field, prev_value in prev_quote.items():
            if field not in new_quote:
                continue
            new_value = new_quote[field]
            # Compare via JSON to handle nested lists like edades_ninos
            if json.dumps(prev_value, sort_keys=True) == json.dumps(new_value, sort_keys=True):
                continue  # No change, nothing to check

            keywords = FIELD_KEYWORDS.get(field, [])
            mentioned = any(_norm(k) in haystack for k in keywords)
            # Also allow the change if the new value itself appears in the
            # customer's text (handles cases like "ahora quiero ir a Tulum"
            # where Tulum isn't a generic keyword but is the literal value).
            if not mentioned and new_value:
                mentioned = _norm(new_value) in haystack if isinstance(new_value, str) else False

            if not mentioned:
                merged[field] = prev_value
                reverted.append(field)

        if reverted:
            print(f"Quote guard rail: reverted fields {reverted} (not mentioned in user text)", flush=True)

        # Consistency post-check: ninos must equal edades_ninos length.
        # If the bot bumped ninos but didn't (or wasn't allowed to) update
        # edades_ninos, the data is inconsistent. Revert BOTH fields to the
        # previous values so the agent panel never shows mismatched
        # children counts. This forces the bot to ask for the age in a
        # future turn.
        try:
            new_ninos = int(merged.get("ninos") or 0)
            new_edades = merged.get("edades_ninos") or []
            if isinstance(new_edades, list) and new_ninos != len(new_edades):
                print(
                    f"Quote guard rail: ninos={new_ninos} but edades_ninos has "
                    f"{len(new_edades)} entries — reverting both to previous values "
                    f"so the bot has to ask for the age",
                    flush=True,
                )
                merged["ninos"] = prev_quote.get("ninos", 0)
                merged["edades_ninos"] = prev_quote.get("edades_ninos", [])
        except (TypeError, ValueError):
            pass

        # Guard rail: destino must be a city/region, NEVER contain a
        # hotel name. Even with explicit prompt instructions the model
        # sometimes slips (e.g. "Hotel Xcaret, Riviera Maya"). If the
        # string starts with "Hotel " or "Hoteles " followed by a
        # proper noun and a comma-separated city, strip the hotel part
        # and move it to `preferencias`. Downstream scrapers assume
        # destino is a valid autocomplete token.
        try:
            dest = (merged.get("destino") or "").strip()
            if dest:
                import re as _re
                m = _re.match(
                    r"^\s*(hoteles?|hotel)\s+(.+?),\s*(.+)$",
                    dest,
                    flags=_re.IGNORECASE,
                )
                if m:
                    hotel_part = m.group(2).strip()
                    city_part = m.group(3).strip()
                    merged["destino"] = city_part
                    existing_pref = (merged.get("preferencias") or "").strip()
                    pref_addition = f"Hotel {hotel_part} específicamente"
                    if existing_pref and pref_addition.lower() not in existing_pref.lower():
                        merged["preferencias"] = f"{existing_pref}; {pref_addition}"
                    else:
                        merged["preferencias"] = pref_addition
                    print(
                        f"Quote guard rail: destino contained hotel name "
                        f"→ split to destino={city_part!r} and "
                        f"preferencias={merged['preferencias']!r}",
                        flush=True,
                    )
        except Exception as e:
            print(f"Quote guard rail: destino hotel-split failed: {e}", flush=True)

        return merged

    def respond(self, convo, user_message, tenant_name=None):
        convo["history"].append({"role": "user", "content": user_message, "ts": datetime.now(MEXICO_TZ).isoformat()})

        # Safety: cap conversation length to prevent runaway API costs
        if len(convo["history"]) > 100:
            convo["history"] = convo["history"][-60:]

        if not self.client:
            return self._mock_respond(convo, user_message)

        # Build messages for Anthropic
        messages = []
        for msg in convo["history"]:
            messages.append({"role": msg["role"], "content": msg["content"]})

        try:
            # Prompt caching: the system prompt (~2,500 tokens) is identical
            # across all turns within a tenant. Marking it with cache_control
            # means the first call pays 1.25x but every subsequent call within
            # 5 minutes pays only 0.1x (90% discount). For an 8-turn convo
            # this cuts total API cost ~30%.
            system_prompt = [{
                "type": "text",
                "text": _build_system_prompt(tenant_name),
                "cache_control": {"type": "ephemeral"},
            }]
            response = self.client.messages.create(
                model=self.model_name,
                system=system_prompt,
                messages=messages,
                # Sonnet 5 runs adaptive thinking by default. For a WhatsApp
                # intake turn it buys nothing and costs plenty: it added ~10s of
                # latency per reply and, worse, ate the whole max_tokens budget
                # on some turns so the bot answered with an empty string.
                thinking={"type": "disabled"},
                max_tokens=1024,
            )
            # Sonnet 5 runs adaptive thinking by default, so content[0] is a
            # ThinkingBlock, not the reply. Pick the first text block instead of
            # indexing blindly — this holds for any model, thinking or not.
            assistant_message = next(
                (b.text for b in response.content if b.type == "text"), ""
            )
        except Exception as e:
            print(f"Anthropic API error: {e}")
            # Remove the user message we just added since we failed to respond
            convo["history"].pop()
            raise

        # Check if the response contains a quote request.
        # Historically we skipped re-processing once a quotation had been
        # delivered. That made the bot ignore clients who asked for a
        # second, separate trip in the same thread. Now we accept a NEW
        # ###QUOTE_REQUEST### even post-delivery and treat it as a fresh
        # trip (the previous search is already preserved in search_history
        # from its scrape completion snapshot).
        if "###QUOTE_REQUEST###" in assistant_message:
            try:
                json_str = assistant_message.split("###QUOTE_REQUEST###")[1].split("###END_QUOTE###")[0].strip()
                quote_data = json.loads(json_str)

                # Code-level guard rail: reject past dates. If fecha_ida
                # is before today, the scraper will find nothing anyway —
                # strip the JSON and replace the bot's response with a
                # helpful "dates have passed" message so the customer can
                # give new dates instead of waiting for a quote that will
                # never come.
                fecha_ida = quote_data.get("fecha_ida", "")
                if fecha_ida:
                    try:
                        from datetime import date as _date
                        ida_date = _date.fromisoformat(fecha_ida)
                        if ida_date < _date.today():
                            print(f"Quote guard rail: rejected past fecha_ida={fecha_ida}", flush=True)
                            assistant_message = assistant_message.split("###QUOTE_REQUEST###")[0].strip()
                            if not assistant_message:
                                assistant_message = "Disculpa, las fechas que mencionaste ya pasaron. ¿Me puedes dar nuevas fechas para tu viaje?"
                            # Skip all quote processing below — fall through
                            # to the history append at the end of respond()
                            convo["history"].append({
                                "role": "assistant",
                                "content": assistant_message,
                                "ts": datetime.now(MEXICO_TZ).isoformat(),
                            })
                            return assistant_message
                    except (ValueError, TypeError):
                        pass  # Unparseable date, let it through

                # Decide if this is a fresh trip (client asked for a new
                # destination / dates after a previous quote was already
                # delivered) or an amendment to the current request.
                # Two signals mean "fresh trip":
                #   - a quotation was already delivered for the previous
                #     request, OR
                #   - the destino changed meaningfully from the previous
                #     quote_request.
                prev_quote = convo.get("quote_request") or {}
                prev_destino = (prev_quote.get("destino") or "").strip().lower()
                new_destino = (quote_data.get("destino") or "").strip().lower()
                destino_changed = bool(prev_destino and new_destino and prev_destino != new_destino)
                had_delivered_quotation = bool(convo.get("quotation"))
                is_fresh_trip = had_delivered_quotation or destino_changed

                # Dedup: if Claude re-emits the SAME ###QUOTE_REQUEST### on a
                # follow-up confirmation turn (e.g. client typed "Di" and
                # then "Si" a second apart, both confirming the same trip),
                # we used to re-run the whole fresh-trip flow and send the
                # handoff line + agent notification TWICE. Skip processing
                # when the core fields are identical to the current live
                # request AND we already kicked this trip recently (< 60s).
                def _core_key(q):
                    return (
                        (q.get("destino") or "").strip().lower(),
                        q.get("fecha_ida") or "",
                        q.get("fecha_vuelta") or "",
                        int(q.get("adultos") or 0),
                        int(q.get("ninos") or 0),
                        (q.get("ciudad_salida") or "").strip().lower(),
                        (q.get("categoria_hotel") or "").strip().lower(),
                        (q.get("tipo") or "").strip().lower(),
                    )
                if prev_quote and _core_key(prev_quote) == _core_key(quote_data):
                    # Check recency via quote_requested_at (seconds).
                    try:
                        last = datetime.fromisoformat(convo.get("quote_requested_at") or "")
                        recent = (datetime.now() - last.replace(tzinfo=None)).total_seconds() < 60
                    except Exception:
                        recent = False
                    if recent:
                        print(f"Skipping duplicate quote_request (same core fields, <60s)", flush=True)
                        # Strip the JSON from the reply and let the history
                        # append at the end of respond() handle the rest;
                        # no state changes, no re-notification.
                        assistant_message = assistant_message.split("###QUOTE_REQUEST###")[0].strip()
                        if not assistant_message:
                            assistant_message = "Ya tengo tu solicitud, el equipo está trabajando en ella. 😊"
                        convo["history"].append({
                            "role": "assistant",
                            "content": assistant_message,
                            "ts": datetime.now(MEXICO_TZ).isoformat(),
                        })
                        return assistant_message

                if prev_quote and not is_fresh_trip:
                    # Amendment to the same trip — preserve fields the
                    # customer didn't explicitly change. Pull the last 3
                    # user messages so a confirmation like "sí" still
                    # counts as mentioning the field that was discussed
                    # in the previous turn.
                    recent_user_msgs = [
                        m["content"]
                        for m in convo.get("history", [])[-6:]
                        if m.get("role") == "user"
                    ]
                    recent_text = " ".join(recent_user_msgs[-3:])
                    quote_data = TravelAgent._preserve_unmentioned_fields(
                        prev_quote, quote_data, recent_text
                    )

                convo["quote_ready"] = True
                convo["quote_request"] = quote_data
                convo["quote_requested_at"] = datetime.now().isoformat()
                # Reset agent submission so updated request appears in agent panel
                convo["prices_submitted"] = False
                convo["prices"] = None
                convo["quotation"] = None
                convo["followups_sent"] = 0
                convo["attachments"] = []
                if is_fresh_trip:
                    # Fresh trip: clear the prior scrape state so the
                    # agent panel doesn't mix yesterday's Las Vegas
                    # options with today's Cancún request. The previous
                    # snapshot already lives in search_history.
                    convo["supplier_results"] = None
                    convo["supplier_raw"] = None
                    convo["supplier_stats"] = None
                    convo["supplier_status"] = None
                    convo["supplier_provider_status"] = {}
                    convo["supplier_searched_at"] = None
                    convo["wa_quotation_sent"] = False
                    # Signal for app.py to re-fire the auto-scrape even
                    # though quote_ready was already True before this turn.
                    convo["quote_replaced_at"] = datetime.now().isoformat()
                # Always use our controlled handoff message
                client_name = quote_data.get("nombre_cliente", "")
                name_greeting = f" {client_name}," if client_name else ","
                destino = quote_data.get("destino", "tu destino")
                # Build handoff message with working hours awareness
                now = datetime.now(MEXICO_TZ)
                weekday = now.weekday()
                hour = now.hour
                is_working = weekday < 5 and 9 <= hour < 17

                if is_working:
                    tiempo_msg = "Te avisamos por aquí en cuanto tengamos tu cotización."
                elif weekday >= 5:  # Weekend
                    tiempo_msg = "Nuestro equipo te tendrá lista tu cotización a partir del lunes."
                else:  # Weekday after hours
                    tiempo_msg = "Nuestro equipo te tendrá lista tu cotización mañana a primera hora."

                # Instant price estimate (historical range "desde $X hasta $Y")
                # is gated by an env var. Disabled by default because anchoring
                # the customer on a ballpark before the real scrape anchors
                # negotiation against the agent — if we come back higher the
                # client feels upsold. Flip to "1" to re-enable later.
                estimate_msg = ""
                if os.getenv("VOYAGE_INSTANT_ESTIMATE", "0") == "1":
                    try:
                        from providers.intelligence import get_instant_estimate
                        estimate = get_instant_estimate(destino, quote_data)
                        if estimate:
                            estimate_msg = f" Opciones para {destino} normalmente van {estimate}."
                    except Exception:
                        pass

                if is_fresh_trip:
                    assistant_message = (
                        f"¡Claro{name_greeting} guardé la cotización anterior por si quieres retomarla después. "
                        f"Nuestro equipo ya está buscando opciones para tu nuevo viaje a {destino}."
                        f"{estimate_msg} "
                        f"{tiempo_msg} 😊"
                    )
                else:
                    assistant_message = (
                        f"¡Perfecto{name_greeting} tengo toda tu información! "
                        f"Nuestro equipo ya está buscando las mejores opciones para tu viaje a {destino}."
                        f"{estimate_msg} "
                        f"{tiempo_msg} 😊"
                    )
                # Add system note so the AI knows the quote was already generated
                convo["history"].append({
                    "role": "assistant",
                    "content": "[SISTEMA: La solicitud de cotización ya fue enviada al equipo. NUNCA vuelvas a generar ###QUOTE_REQUEST### para este mismo viaje. Si el cliente pide explícitamente otro viaje distinto (otro destino / otras fechas), SÍ puedes generar un nuevo ###QUOTE_REQUEST### con los datos del nuevo viaje — guardaremos el anterior automáticamente. Si pregunta cuánto tardará, di que el equipo está trabajando. Si pide cambios al actual, pregunta qué quiere cambiar. NO repitas el mensaje de 'buscando opciones'.]",
                    "ts": datetime.now(MEXICO_TZ).isoformat(),
                })
            except (json.JSONDecodeError, IndexError):
                pass

        # Strip any JSON if it leaked through after quotation delivery
        if "###QUOTE_REQUEST###" in assistant_message:
            assistant_message = assistant_message.split("###QUOTE_REQUEST###")[0].strip()
            if not assistant_message:
                assistant_message = "¡Gracias! Nuestro equipo se pondrá en contacto contigo para los siguientes pasos."

        # Detect and strip human attention marker
        needs_human = False
        human_reason = ""

        if "###NEEDS_HUMAN###" in assistant_message:
            assistant_message = assistant_message.replace("###NEEDS_HUMAN###", "").strip()
            needs_human = True
            human_reason = "IA solicita intervencion humana"

        if convo.get("quotation"):
            needs_human = True
            human_reason = "Cliente respondio a cotizacion"

        if convo.get("has_error"):
            needs_human = True
            human_reason = "Error en conversacion"

        if needs_human:
            convo["needs_human"] = True
            convo["human_handled"] = False
            convo["human_reason"] = human_reason

        # Append CLEAN message to history (after all stripping)
        convo["history"].append({"role": "assistant", "content": assistant_message, "ts": datetime.now(MEXICO_TZ).isoformat()})

        return assistant_message

    def _mock_respond(self, convo, user_message):
        """Fallback when no API key is set -- simulates the conversation."""
        msg_count = len([m for m in convo["history"] if m["role"] == "user"])

        if msg_count == 1:
            resp = "¡Hola! Me da mucho gusto atenderte. ¿A dónde te gustaría viajar y en qué fechas estás pensando?"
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

        convo["history"].append({"role": "assistant", "content": resp, "ts": datetime.now(MEXICO_TZ).isoformat()})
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

    def generate_quotation(self, convo, prices, tenant_name=None):
        """Concatenated full-message form (kept for display/storage)."""
        return "\n\n".join(self.generate_quotation_parts(convo, prices, tenant_name))

    def generate_quotation_parts(self, convo, prices, tenant_name=None):
        """Return quotation as a list of messages: header, one per option,
        footer. The WhatsApp sender iterates through this list and sends
        each part as a separate message so the client isn't hit with a
        wall of text. Cleaner per-option cards with flight legs broken
        out line by line."""
        quote = convo.get("quote_request") or {}
        client_name = self._title_case(quote.get("nombre_cliente", "Cliente"))
        destino = self._title_case(quote.get("destino", ""))
        fecha_ida_raw = quote.get("fecha_ida", "")
        fecha_vuelta_raw = quote.get("fecha_vuelta", "")
        adultos = quote.get("adultos", 0)
        ninos = quote.get("ninos", 0)
        total_travelers = adultos + ninos
        tipo = quote.get("tipo", "")

        def _pl(n, singular, plural):
            return f"{n} {singular if n == 1 else plural}"
        viajeros_parts_str = [_pl(adultos, "adulto", "adultos")]
        if ninos:
            viajeros_parts_str.append(_pl(ninos, "niño", "niños"))
        viajeros_str = ", ".join(viajeros_parts_str)

        fechas_str = self._format_date_range(fecha_ida_raw, fecha_vuelta_raw)
        brand = (tenant_name or "").strip() or "Agencia de Viajes"

        is_package = any(
            k in (tipo or "").lower()
            for k in ("vuelo", "paquete", "flight", "package")
        )

        parts = []

        # Header — clean, low-emoji, Booking/Expedia-style: brand line,
        # personalized intro, and a compact spec row. The emoji-prefix
        # icons on every data row were adding visual noise without
        # helping readability, so we drop them in favor of plain text.
        n_opts = len(prices)
        opciones_word = "opción" if n_opts == 1 else "opciones"

        # Night count for the spec row — pros show it next to the dates
        # so the client can verify the trip length at a glance.
        nights = 0
        try:
            d1 = datetime.strptime(fecha_ida_raw, "%Y-%m-%d")
            d2 = datetime.strptime(fecha_vuelta_raw, "%Y-%m-%d")
            nights = max(0, (d2 - d1).days)
        except (ValueError, TypeError):
            pass
        # Conversational header — short, one-sentence intro. The brand
        # name is redundant (WhatsApp shows the sender name already).
        noches_prose = f" ({nights} noches)" if nights else ""
        header = (
            f"Hola {client_name}, aquí tienes tu cotización para *{destino}* "
            f"{fechas_str}{noches_prose}, {viajeros_str}."
        )
        parts.append(header)

        # One message per option. Each option leads with the hotel name
        # + stars, then a bold price anchor, then a single flight summary
        # line per direction, then the note in italics. No 🏨 💰 ✨
        # decoration — clutter the client doesn't need.
        for i, price in enumerate(prices, 1):
            hotel_pp = self._parse_price(price.get("price_per_person", ""))
            flight_pp = self._parse_price(price.get("flight_price", ""))
            total_pp = hotel_pp + flight_pp
            total_all = total_pp * total_travelers
            hotel_name = self._title_case(price.get("hotel", "N/A"))
            stars = price.get("stars") or price.get("hotel_stars")
            try:
                stars_int = int(stars) if stars else 0
            except (TypeError, ValueError):
                stars_int = 0
            stars_suffix = f"  {'★' * stars_int}" if stars_int else ""

            # One short message per option. Aim for 3-4 lines max:
            # title line, price line, optional flight line, optional
            # note. No ref codes, no long prose.
            title = f"*Opción {i}: {hotel_name}*"
            if stars_int:
                title += f" {'★' * stars_int}"

            # Price line — compact.
            if is_package and flight_pp == 0 and total_pp > 0:
                price_line = (
                    f"*{self._format_price(total_pp)}* por persona. "
                    f"Total {self._format_price(total_all)}."
                )
            else:
                bits = []
                if flight_pp > 0:
                    bits.append(
                        f"Hotel {self._format_price(hotel_pp)} y vuelo "
                        f"{self._format_price(flight_pp)} por persona."
                    )
                if total_pp > 0:
                    bits.append(
                        f"*{self._format_price(total_pp)}* por persona. "
                        f"Total {self._format_price(total_all)}."
                    )
                price_line = "\n".join(bits)

            flight_line = self._flight_sentence(price, is_package)

            lines = [title, price_line]
            if flight_line:
                lines.append(flight_line)
            if price.get("notes"):
                lines.append(f"_{price['notes']}_")

            parts.append("\n".join(l for l in lines if l))

        # Footer — explicit numeric-reply CTA so the client knows the
        # interaction is "responde N", plus a one-line disclaimer.
        if n_opts == 1:
            cta = "Responde *sí* si quieres apartarla, o dime si prefieres ajustar algo (fechas, hotel, categoría)."
        else:
            numeros = ", ".join(str(i) for i in range(1, n_opts))
            cta = f"Responde con *{numeros} o {n_opts}* según la opción que prefieres, o dime si quieres ajustar algo (fechas, hotel, categoría)."
        footer = [
            cta,
            "",
            "_Precios sujetos a disponibilidad._",
        ]
        parts.append("\n".join(footer))

        return parts

    @staticmethod
    def _format_date_range(fecha_ida, fecha_vuelta):
        """Compact human-friendly date range. Same month: 'del 4 al 9 de
        julio 2026'. Different month: '4 de julio al 9 de agosto 2026'.
        Falls back to the raw strings if parsing fails."""
        MESES = [
            "", "enero", "febrero", "marzo", "abril", "mayo", "junio",
            "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre",
        ]
        try:
            d1 = datetime.strptime(fecha_ida, "%Y-%m-%d")
            d2 = datetime.strptime(fecha_vuelta, "%Y-%m-%d")
        except (ValueError, TypeError):
            # Fall back to whatever we got
            if fecha_ida and fecha_vuelta:
                return f"{fecha_ida} al {fecha_vuelta}"
            return fecha_ida or fecha_vuelta or ""
        if d1.month == d2.month and d1.year == d2.year:
            return f"del {d1.day} al {d2.day} de {MESES[d1.month]} {d1.year}"
        if d1.year == d2.year:
            return f"{d1.day} de {MESES[d1.month]} al {d2.day} de {MESES[d2.month]} {d1.year}"
        return (
            f"{d1.day} de {MESES[d1.month]} {d1.year} al "
            f"{d2.day} de {MESES[d2.month]} {d2.year}"
        )

    # IATA → human city label. Covers every Mexican commercial airport
    # plus the US/Canada/Caribbean destinations the agency touches most.
    # Unknown codes fall through to the original IATA.
    _IATA_CITY = {
        # Mexico
        "MEX": "Ciudad de México",
        "NLU": "AIFA (Ciudad de México)",
        "TLC": "Toluca",
        "GDL": "Guadalajara", "MTY": "Monterrey", "CUN": "Cancún",
        "PVR": "Puerto Vallarta", "SJD": "Los Cabos", "BJX": "Bajío",
        "MZT": "Mazatlán", "ZIH": "Ixtapa-Zihuatanejo", "HUX": "Huatulco",
        "OAX": "Oaxaca", "VER": "Veracruz", "MID": "Mérida",
        "ACA": "Acapulco", "LAP": "La Paz", "CUU": "Chihuahua",
        "CJS": "Ciudad Juárez", "TIJ": "Tijuana", "CZM": "Cozumel",
        "CPE": "Campeche", "CTM": "Chetumal", "VSA": "Villahermosa",
        "SLP": "San Luis Potosí", "AGU": "Aguascalientes",
        "QRO": "Querétaro", "TAM": "Tampico", "REX": "Reynosa",
        "TRC": "Torreón", "DGO": "Durango", "ZCL": "Zacatecas",
        "PBC": "Puebla", "UPN": "Uruapan", "CUL": "Culiacán",
        "HMO": "Hermosillo", "CEN": "Ciudad Obregón", "LMM": "Los Mochis",
        "MXL": "Mexicali", "LZC": "Lázaro Cárdenas", "MTT": "Minatitlán",
        "PAZ": "Poza Rica", "PXM": "Puerto Escondido", "TGZ": "Tuxtla Gutiérrez",
        # US
        "LAX": "Los Ángeles", "JFK": "Nueva York (JFK)", "EWR": "Nueva York (Newark)",
        "LGA": "Nueva York (LGA)", "MIA": "Miami", "MCO": "Orlando",
        "SFO": "San Francisco", "LAS": "Las Vegas", "ORD": "Chicago",
        "DFW": "Dallas", "IAH": "Houston", "ATL": "Atlanta",
        "SAN": "San Diego", "PHX": "Phoenix", "SEA": "Seattle",
        "BOS": "Boston", "DCA": "Washington DC", "IAD": "Washington Dulles",
        "DEN": "Denver", "MSP": "Minneapolis", "DTW": "Detroit",
        # Canada
        "YYZ": "Toronto", "YVR": "Vancouver", "YUL": "Montreal",
        # Caribbean / Latam common
        "HAV": "La Habana", "PUJ": "Punta Cana", "SDQ": "Santo Domingo",
        "SJU": "San Juan", "MBJ": "Montego Bay", "NAS": "Nassau",
        "BOG": "Bogotá", "LIM": "Lima", "SCL": "Santiago",
        "BUE": "Buenos Aires", "GRU": "São Paulo", "GIG": "Río de Janeiro",
        # Europe key
        "MAD": "Madrid", "BCN": "Barcelona", "CDG": "París",
        "LHR": "Londres", "FCO": "Roma", "AMS": "Amsterdam",
    }

    @classmethod
    def _iata_to_city(cls, code: str) -> str:
        code = (code or "").strip().upper()
        return cls._IATA_CITY.get(code, code)

    @classmethod
    def _humanize_schedule(cls, schedule: str) -> str:
        """Convert "12:35-13:57 TLC-PVR" → "Toluca → Puerto Vallarta, 12:35-13:57".
        If the pattern doesn't match, returns the input unchanged."""
        import re
        s = (schedule or "").strip()
        if not s:
            return s
        # Match time range + airport pair in any order; tolerate extra trailing words.
        time_m = re.search(r"(\d{1,2}:\d{2})\s*[-a→]\s*(\d{1,2}:\d{2})", s)
        ap_m = re.search(r"\b([A-Z]{3})\s*[-→]\s*([A-Z]{3})\b", s)
        if not (time_m and ap_m):
            return s
        t1, t2 = time_m.group(1), time_m.group(2)
        a1, a2 = ap_m.group(1), ap_m.group(2)
        c1, c2 = cls._iata_to_city(a1), cls._iata_to_city(a2)
        # Carry through "directo" / "N escala" hints if present.
        stops_hint = ""
        sm = re.search(r"\b(directo|\d+\s*escalas?)\b", s, flags=re.IGNORECASE)
        if sm:
            stops_hint = f", {sm.group(1).lower()}"
        return f"{c1} - {c2}, {t1} - {t2}{stops_hint}"

    def _flight_sentence(self, price, is_package: bool) -> str:
        """Render the flight info as a single prose sentence instead of
        stacked Ida / Regreso bullets. Returns '' when we genuinely know
        nothing; falls back to a generic 'vuelo incluido' note on packages
        so the option doesn't read as hotel-only.

        Examples:
            'Volaris, ida 12:35 TLC-PVR y regreso 14:27 PVR-TLC, directo ambos tramos.'
            'Vuelo incluido — el itinerario se confirma al apartar.'
        """
        ida = self._humanize_schedule((price.get("flight_schedule_ida") or "").strip())
        vuelta = self._humanize_schedule((price.get("flight_schedule_vuelta") or "").strip())
        airline_ida = self._title_case((price.get("flight_airline") or "").strip())
        airline_vuelta = self._title_case((price.get("flight_airline_vuelta") or "").strip()) or airline_ida

        if ida and vuelta:
            same_carrier = airline_ida and (airline_ida == airline_vuelta)
            if same_carrier:
                return f"Vuelos {airline_ida}.\nIda: {ida}\nRegreso: {vuelta}"
            ida_c = f" ({airline_ida})" if airline_ida else ""
            vuelta_c = f" ({airline_vuelta})" if airline_vuelta else ""
            return f"Ida: {ida}{ida_c}\nRegreso: {vuelta}{vuelta_c}"
        if ida:
            c = f" con {airline_ida}" if airline_ida else ""
            return f"Ida: {ida}{c}"
        if vuelta:
            c = f" con {airline_vuelta}" if airline_vuelta else ""
            return f"Regreso: {vuelta}{c}"
        combined = (price.get("flight_schedule") or "").strip()
        if combined:
            hum = self._humanize_schedule(combined)
            c = f" con {airline_ida}" if airline_ida else ""
            return f"Vuelo: {hum}{c}"
        if is_package:
            return "Vuelo incluido."
        return ""

    def _format_flight_legs(self, price):
        """Return a list of strings, one per flight leg. Each line has
        the schedule + airline on its own line so the client can scan
        them quickly without parsing a dense comma-separated mash.

        Examples returned:
            ["✈️ Ida: 18:55 MEX→CUN · Aeroméxico",
             "↩️ Regreso: 18:34 CUN→MEX · VivaAerobus"]

        Falls back to a single combined line when the split fields are
        missing but the legacy combined flight_schedule string is there.
        Returns [] when nothing useful is available.
        """
        ida = (price.get("flight_schedule_ida") or "").strip()
        vuelta = (price.get("flight_schedule_vuelta") or "").strip()
        airline_ida = self._title_case((price.get("flight_airline") or "").strip())
        airline_vuelta = self._title_case((price.get("flight_airline_vuelta") or "").strip()) or airline_ida
        lines = []
        if ida:
            carrier = f" · {airline_ida}" if airline_ida else ""
            lines.append(f"Ida: {ida}{carrier}")
        if vuelta:
            carrier = f" · {airline_vuelta}" if airline_vuelta else ""
            lines.append(f"Regreso: {vuelta}{carrier}")
        if not lines:
            combined = (price.get("flight_schedule") or "").strip()
            if combined:
                carrier = f" · {airline_ida}" if airline_ida else ""
                lines.append(f"Vuelo: {combined}{carrier}")
        return lines

    def _format_flight_detail(self, price):
        """Build a single-line flight summary from the schedule + airline
        fields the agent has in the form. Returns empty string if nothing
        useful is available. Examples:
            'Vuelo: 18:55 MEX→CUN / 18:34 CUN→MEX · Aeroméxico'
            'Vuelo: Aeroméxico (ida) · VivaAerobus (regreso)'
        """
        ida = (price.get("flight_schedule_ida") or "").strip()
        vuelta = (price.get("flight_schedule_vuelta") or "").strip()
        airline_ida = (price.get("flight_airline") or "").strip()
        airline_vuelta = (price.get("flight_airline_vuelta") or "").strip() or airline_ida

        parts = []
        if ida:
            parts.append(ida)
        if vuelta:
            parts.append(vuelta)
        schedule = " / ".join(parts)

        carriers = []
        if airline_ida and airline_vuelta and airline_ida != airline_vuelta:
            carriers = [f"{airline_ida} (ida)", f"{airline_vuelta} (regreso)"]
        elif airline_ida:
            carriers = [airline_ida]

        if schedule and carriers:
            return f"Vuelo: {schedule} · {' · '.join(carriers)}"
        if schedule:
            return f"Vuelo: {schedule}"
        if carriers:
            return f"Vuelo: {' · '.join(carriers)}"
        return ""
