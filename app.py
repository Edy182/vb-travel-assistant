from flask import Flask, render_template, request, jsonify, send_file, session, redirect, url_for
from dotenv import load_dotenv
import os
import io
import threading
from datetime import datetime, timedelta
from functools import wraps
from twilio.rest import Client as TwilioClient
from twilio.twiml.messaging_response import MessagingResponse

load_dotenv(override=True)

from chat import TravelAgent
from db import init_db, load_conversation, save_conversation, load_all_conversations, log_error, load_errors, delete_conversation
from suppliers import search_hotels

app = Flask(__name__)
app.secret_key = os.getenv("SECRET_KEY", os.urandom(24).hex())
agent = TravelAgent()
init_db()

AGENT_PASSWORD = os.getenv("AGENT_PASSWORD", "vb2024")
NOTIFY_NUMBERS = [n.strip() for n in os.getenv("NOTIFY_NUMBERS", "").split(",") if n.strip()]


def require_auth(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if not session.get("authenticated"):
            if request.is_json:
                return jsonify({"error": "Unauthorized"}), 401
            return redirect(url_for("login"))
        return f(*args, **kwargs)
    return decorated

# Twilio setup
twilio_client = TwilioClient(
    os.getenv("TWILIO_ACCOUNT_SID"),
    os.getenv("TWILIO_AUTH_TOKEN"),
)
TWILIO_WHATSAPP_NUMBER = os.getenv("TWILIO_WHATSAPP_NUMBER", "whatsapp:+14155238886")


def check_followups():
    """Background thread that checks for pending quotes and sends follow-up messages."""
    while True:
        import time
        time.sleep(60)  # Check every minute
        now = datetime.now()
        for sid, convo in load_all_conversations().items():
            if not convo.get("quote_ready") or convo.get("prices_submitted"):
                continue

            requested_at = convo.get("quote_requested_at")
            if not requested_at:
                continue

            requested_time = datetime.fromisoformat(requested_at)
            elapsed = now - requested_time
            followups_sent = convo.get("followups_sent", 0)

            # 4-hour follow-up
            if elapsed > timedelta(hours=4) and followups_sent == 0:
                client_name = convo.get("quote_request", {}).get("nombre_cliente", "")
                name = f" {client_name}" if client_name else ""
                msg = f"Hola{name}, seguimos trabajando en tu cotización. No te hemos olvidado, te avisamos en cuanto esté lista. 😊"
                convo["history"].append({"role": "assistant", "content": msg})
                convo["followup_messages"] = convo.get("followup_messages", [])
                convo["followup_messages"].append(msg)
                convo["followups_sent"] = 1
                save_conversation(sid, convo)

            # 24-hour follow-up
            elif elapsed > timedelta(hours=24) and followups_sent == 1:
                client_name = convo.get("quote_request", {}).get("nombre_cliente", "")
                name = f" {client_name}" if client_name else ""
                msg = f"Hola{name}, tu cotización está tomando un poco más de lo esperado. Nuestro equipo está asegurándose de conseguirte las mejores opciones. Te tendremos noticias pronto. 🙏"
                convo["history"].append({"role": "assistant", "content": msg})
                convo["followup_messages"] = convo.get("followup_messages", [])
                convo["followup_messages"].append(msg)
                convo["followups_sent"] = 2
                save_conversation(sid, convo)


# Start follow-up checker in background
followup_thread = threading.Thread(target=check_followups, daemon=True)
followup_thread.start()


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/apple-touch-icon.png")
@app.route("/apple-touch-icon-precomposed.png")
@app.route("/favicon.ico")
def serve_icon():
    return send_file(os.path.join("static", "apple-touch-icon.png"), mimetype="image/png")


@app.route("/sw.js")
def serve_sw():
    """Serve service worker from root so its scope covers the entire app."""
    from flask import make_response
    resp = make_response(send_file(os.path.join("static", "sw.js"), mimetype="application/javascript"))
    resp.headers["Service-Worker-Allowed"] = "/"
    return resp


@app.route("/manifest.json")
def serve_manifest():
    return send_file(os.path.join("static", "manifest.json"), mimetype="application/json")


@app.route("/privacy")
def privacy():
    return render_template("privacy.html")


@app.route("/design-preview")
def design_preview():
    return render_template("design_preview.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        if request.form.get("password") == AGENT_PASSWORD:
            session["authenticated"] = True
            return redirect(url_for("agent_panel"))
        return render_template("login.html", error=True)
    return render_template("login.html", error=False)


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


@app.route("/agent")
@require_auth
def agent_panel():
    """Panel for the travel agent to see requests and input prices."""
    return render_template("agent.html")


@app.route("/errors")
@require_auth
def errors_panel():
    """Panel to see conversation errors and stuck clients."""
    return render_template("errors.html")


@app.route("/monitor")
@require_auth
def monitor_panel():
    """Panel to monitor ALL conversations with quality flags."""
    return render_template("monitor.html")


def analyze_conversation_quality(history):
    """Detect quality issues in a conversation using heuristics."""
    flags = []
    if not history:
        return flags

    user_msgs = [m for m in history if m["role"] == "user"]
    bot_msgs = [m for m in history if m["role"] == "assistant" and not m.get("content", "").startswith("[SISTEMA") and not m.get("content", "").startswith("[AGENTE")]

    # 1. Frustration keywords
    frustration_words = [
        "no entiendes", "no me entiendes", "ya te dije", "otra vez",
        "no es lo que", "no eso no", "te estoy diciendo", "no funciona",
        "eso ya lo dije", "repito", "no sirve", "no me ayudas",
        "mal", "error", "incorrecto", "equivocado",
    ]
    for msg in user_msgs:
        content_lower = msg.get("content", "").lower()
        for keyword in frustration_words:
            if keyword in content_lower:
                flags.append({"type": "frustration", "label": "Cliente frustrado", "detail": f'"{keyword}" detectado'})
                break
        if flags and flags[-1]["type"] == "frustration":
            break  # One flag is enough

    # 2. Customer repeated a question (similar messages)
    if len(user_msgs) >= 3:
        for i in range(1, len(user_msgs)):
            prev = user_msgs[i-1].get("content", "").lower().strip()
            curr = user_msgs[i].get("content", "").lower().strip()
            if len(prev) > 10 and len(curr) > 10:
                # Simple similarity: check if >60% of words overlap
                prev_words = set(prev.split())
                curr_words = set(curr.split())
                if prev_words and curr_words:
                    overlap = len(prev_words & curr_words) / max(len(prev_words), len(curr_words))
                    if overlap > 0.6:
                        flags.append({"type": "repeated", "label": "Mensaje repetido", "detail": "El cliente repitio algo similar"})
                        break

    # 3. AI looping (giving very similar responses)
    if len(bot_msgs) >= 2:
        for i in range(1, len(bot_msgs)):
            prev = bot_msgs[i-1].get("content", "").lower().strip()
            curr = bot_msgs[i].get("content", "").lower().strip()
            if len(prev) > 20 and len(curr) > 20:
                prev_words = set(prev.split())
                curr_words = set(curr.split())
                if prev_words and curr_words:
                    overlap = len(prev_words & curr_words) / max(len(prev_words), len(curr_words))
                    if overlap > 0.7:
                        flags.append({"type": "looping", "label": "IA repitiendo", "detail": "Respuestas muy similares detectadas"})
                        break

    # 4. Unusually long conversation without quote
    user_count = len(user_msgs)
    if user_count > 12:
        flags.append({"type": "long", "label": "Conversacion larga", "detail": f"{user_count} mensajes del cliente sin cotizacion"})
    elif user_count > 8:
        flags.append({"type": "long_warning", "label": "Conversacion extensa", "detail": f"{user_count} mensajes del cliente"})

    return flags


@app.route("/api/monitor", methods=["GET"])
@require_auth
def get_monitor():
    """Returns ALL conversations with quality flags and preview."""
    conversations = []
    for sid, convo in load_all_conversations().items():
        history = convo.get("history", [])
        quote_req = convo.get("quote_request", {})

        # Get last 4 messages for preview (skip system messages)
        visible_msgs = [m for m in history if not m.get("content", "").startswith("[SISTEMA")]
        preview = visible_msgs[-4:] if len(visible_msgs) > 4 else visible_msgs

        # Quality flags
        flags = analyze_conversation_quality(history)

        # Add error flag
        if convo.get("has_error"):
            flags.insert(0, {"type": "error", "label": "Error", "detail": convo.get("last_error", "")[:80]})

        # Add needs-human flag
        if convo.get("needs_human") and not convo.get("human_handled"):
            flags.insert(0, {"type": "human", "label": "Pide agente", "detail": convo.get("human_reason", "")})

        # Determine stage
        if convo.get("prices_submitted"):
            stage = "cotizado"
        elif convo.get("quote_ready"):
            stage = "esperando_precios"
        elif convo.get("needs_human"):
            stage = "necesita_agente"
        else:
            stage = "en_curso"

        # First and last message timestamps
        first_ts = history[0].get("ts", "") if history else ""
        last_ts = history[-1].get("ts", "") if history else ""

        conversations.append({
            "session_id": sid,
            "client_name": quote_req.get("nombre_cliente", ""),
            "destino": quote_req.get("destino", ""),
            "channel": "WhatsApp" if sid.startswith("wa_") else "Web",
            "stage": stage,
            "lead_status": convo.get("lead_status", "nuevo"),
            "msg_count": len(history),
            "user_msg_count": len([m for m in history if m["role"] == "user"]),
            "first_ts": first_ts,
            "last_ts": last_ts,
            "flags": flags,
            "preview": [{"role": m["role"], "content": m["content"][:200], "ts": m.get("ts")} for m in preview],
        })

    # Sort: flagged first, then by most recent activity
    conversations.sort(key=lambda c: (
        -len(c["flags"]),  # More flags = higher priority
        -(1 if any(f["type"] in ("error", "frustration", "human") for f in c["flags"]) else 0),
        c["last_ts"] or "",
    ), reverse=False)
    # Reverse because we want most recent last_ts at top within same flag count
    conversations.sort(key=lambda c: (
        -len(c["flags"]),
        -(1 if any(f["type"] in ("error", "frustration", "human") for f in c["flags"]) else 0),
    ))

    return jsonify(conversations)


@app.route("/api/errors", methods=["GET"])
@require_auth
def get_errors():
    """Returns recent errors and conversations that need attention."""
    errors = load_errors(50)
    # Also find conversations with errors or stuck in limbo
    stuck = []
    for sid, convo in load_all_conversations().items():
        needs_attention = False
        reason = ""
        if convo.get("has_error"):
            needs_attention = True
            reason = "Error: " + convo.get("last_error", "Unknown")
        elif convo.get("quote_ready") and not convo.get("prices_submitted"):
            requested_at = convo.get("quote_requested_at", "")
            if requested_at:
                from datetime import datetime
                try:
                    req_time = datetime.fromisoformat(requested_at)
                    if (datetime.now() - req_time).total_seconds() > 86400:
                        needs_attention = True
                        reason = "Cotizacion pendiente hace mas de 24h"
                except (ValueError, TypeError):
                    pass
        if needs_attention:
            quote_req = convo.get("quote_request", {})
            stuck.append({
                "session_id": sid,
                "client_name": quote_req.get("nombre_cliente", "Desconocido"),
                "channel": "WhatsApp" if sid.startswith("wa_") else "Web",
                "reason": reason,
                "history_length": len(convo.get("history", [])),
                "last_message": convo.get("history", [{}])[-1].get("content", "")[:100] if convo.get("history") else "",
            })
    return jsonify({"errors": errors, "stuck": stuck})


@app.route("/history")
@require_auth
def history_panel():
    """Panel for the travel agent to see past quotations."""
    return render_template("history.html")


@app.route("/api/quote-history", methods=["GET"])
@require_auth
def quote_history():
    """Returns all completed quotes."""
    completed = []
    for sid, convo in load_all_conversations().items():
        if convo.get("prices_submitted") and convo.get("quotation"):
            quote_req = convo.get("quote_request", {})
            completed.append({
                "session_id": sid,
                "client_name": quote_req.get("nombre_cliente", "Cliente"),
                "destino": quote_req.get("destino", ""),
                "fecha_ida": quote_req.get("fecha_ida", ""),
                "fecha_vuelta": quote_req.get("fecha_vuelta", ""),
                "adultos": quote_req.get("adultos", 0),
                "ninos": quote_req.get("ninos", 0),
                "tipo": quote_req.get("tipo", ""),
                "categoria": quote_req.get("categoria_hotel", ""),
                "prices": convo.get("prices", []),
                "channel": "WhatsApp" if sid.startswith("wa_") else "Web",
                "quote_requested_at": convo.get("quote_requested_at", ""),
                "lead_status": convo.get("lead_status", "cotizado"),
            })
    # Sort by most recent first
    completed.sort(key=lambda x: x.get("quote_requested_at", ""), reverse=True)
    return jsonify(completed)


@app.route("/api/chat", methods=["POST"])
def chat():
    data = request.json
    session_id = data.get("session_id", "default")
    message = data.get("message", "")

    convo = load_conversation(session_id)
    if convo is None:
        convo = agent.new_conversation()

    was_quote_ready = convo.get("quote_ready", False)
    response = agent.respond(convo, message)
    save_conversation(session_id, convo)

    # Auto-search suppliers when quote becomes ready (web chat)
    print(f"[Chat] session={session_id} quote_ready={convo.get('quote_ready')} was={was_quote_ready}", flush=True)
    if convo.get("quote_ready") and not was_quote_ready:
        quote_req = convo.get("quote_request", {})
        threading.Thread(
            target=_auto_search_suppliers,
            args=(session_id, quote_req),
            daemon=True,
        ).start()

    return jsonify({
        "response": response,
        "quote_ready": convo.get("quote_ready", False),
        "quote_request": convo.get("quote_request", None),
    })


@app.route("/whatsapp", methods=["POST"])
def whatsapp_webhook():
    """Receive incoming WhatsApp messages via Twilio."""
    from_number = request.form.get("From", "")
    body = request.form.get("Body", "").strip()

    if not body:
        return str(MessagingResponse())

    # Use phone number as session ID
    session_id = f"wa_{from_number.replace('whatsapp:', '').replace('+', '')}"

    convo = load_conversation(session_id)
    if convo is None:
        convo = agent.new_conversation()
        convo["whatsapp_number"] = from_number

    try:
        was_quote_ready = convo.get("quote_ready", False)
        was_needs_human = convo.get("needs_human", False)

        response_text = agent.respond(convo, body)
        save_conversation(session_id, convo)
        send_whatsapp_message(from_number, response_text)

        # Notify agents and auto-search suppliers on new quote request
        if convo.get("quote_ready") and not was_quote_ready:
            quote_req = convo.get("quote_request", {})
            client = quote_req.get("nombre_cliente", "Cliente")
            dest = quote_req.get("destino", "")
            notify_agents(f"Nueva solicitud de cotizacion:\n*{client}* - {dest}\n\nRevisa el panel de agente.")
            # Auto-search suppliers in background
            threading.Thread(
                target=_auto_search_suppliers,
                args=(session_id, quote_req),
                daemon=True,
            ).start()

        # Notify agents when human attention needed
        if convo.get("needs_human") and not was_needs_human:
            quote_req = convo.get("quote_request", {})
            client = quote_req.get("nombre_cliente", "Cliente")
            reason = convo.get("human_reason", "")
            notify_agents(f"Atencion requerida:\n*{client}* - {reason}\n\nRevisa el panel de agente.")

        # Send quotation if just delivered
        if convo.get("quotation") and not convo.get("wa_quotation_sent"):
            send_whatsapp_message(from_number, convo["quotation"])
            convo["wa_quotation_sent"] = True
            save_conversation(session_id, convo)
    except Exception as e:
        print(f"WhatsApp webhook error: {e}")
        log_error(session_id, "whatsapp_error", str(e), {
            "from": from_number,
            "body": body,
            "history_length": len(convo.get("history", [])),
        })
        # Mark conversation as having an error so agent can see it
        convo["has_error"] = True
        convo["last_error"] = str(e)
        save_conversation(session_id, convo)
        send_whatsapp_message(from_number, "Disculpa, tuve un problema tecnico. Tu informacion esta guardada y un agente te contactara pronto para ayudarte.")

    return str(MessagingResponse())


def notify_agents(message):
    """Send WhatsApp notification to agent personal numbers."""
    for number in NOTIFY_NUMBERS:
        try:
            send_whatsapp_message(number, message)
        except Exception as e:
            print(f"Notify error to {number}: {e}")


def send_whatsapp_message(to_number, message):
    """Send a WhatsApp message via Twilio."""
    try:
        twilio_client.messages.create(
            body=message,
            from_=TWILIO_WHATSAPP_NUMBER,
            to=to_number,
        )
    except Exception as e:
        print(f"Twilio send error: {e}")


def _auto_search_suppliers(session_id, quote_request):
    """Background task: search suppliers and store results in conversation."""
    import sys
    try:
        # Mark as searching
        convo = load_conversation(session_id)
        if convo:
            convo["supplier_status"] = "searching"
            save_conversation(session_id, convo)

        print(f"Auto-searching suppliers for {session_id}...", flush=True)
        import traceback
        try:
            results = search_hotels(quote_request)
        except Exception as search_err:
            print(f"search_hotels CRASHED: {search_err}", flush=True)
            traceback.print_exc()
            raise
        convo = load_conversation(session_id)
        if convo:
            convo["supplier_results"] = results
            convo["supplier_status"] = "done"
            convo["supplier_searched_at"] = datetime.now().isoformat()
            save_conversation(session_id, convo)
            print(f"Supplier search done for {session_id}: {len(results.get('results', []))} options found")
    except Exception as e:
        print(f"Supplier search error for {session_id}: {e}")
        convo = load_conversation(session_id)
        if convo:
            convo["supplier_status"] = "error"
            convo["supplier_results"] = {"results": [], "errors": [str(e)], "source": "error"}
            save_conversation(session_id, convo)


@app.route("/api/supplier-results/<session_id>", methods=["GET"])
@require_auth
def get_supplier_results(session_id):
    """Returns auto-fetched supplier results for a quote."""
    convo = load_conversation(session_id)
    if convo is None:
        return jsonify({"error": "Not found"}), 404
    results = convo.get("supplier_results", {"results": [], "errors": [], "source": "none"})
    return jsonify(results)


@app.route("/api/search-suppliers/<session_id>", methods=["POST"])
@require_auth
def trigger_supplier_search(session_id):
    """Manually trigger a supplier search for a quote."""
    convo = load_conversation(session_id)
    if convo is None:
        return jsonify({"error": "Not found"}), 404
    if not convo.get("quote_request"):
        return jsonify({"error": "No quote request"}), 400
    # Run search in background
    threading.Thread(
        target=_auto_search_suppliers,
        args=(session_id, convo["quote_request"]),
        daemon=True,
    ).start()
    return jsonify({"status": "searching"})


@app.route("/api/pending-quotes", methods=["GET"])
@require_auth
def pending_quotes():
    """Returns quote requests waiting for agent to input prices."""
    pending = []
    for sid, convo in load_all_conversations().items():
        if convo.get("quote_ready") and not convo.get("prices_submitted"):
            supplier_results = convo.get("supplier_results", {})
            pending.append({
                "session_id": sid,
                "quote_request": convo["quote_request"],
                "lead_status": convo.get("lead_status", "nuevo"),
                "supplier_results": supplier_results.get("results", []),
                "supplier_source": convo.get("supplier_status", "none") if not supplier_results.get("results") else supplier_results.get("source", "none"),
            })
    return jsonify(pending)


@app.route("/api/needs-attention", methods=["GET"])
@require_auth
def needs_attention():
    """Returns conversations that need human agent attention."""
    attention = []
    for sid, convo in load_all_conversations().items():
        if convo.get("needs_human") and not convo.get("human_handled"):
            quote_req = convo.get("quote_request", {})
            last_msg = ""
            for m in reversed(convo.get("history", [])):
                if m["role"] == "user":
                    last_msg = m["content"][:100]
                    break
            attention.append({
                "session_id": sid,
                "client_name": quote_req.get("nombre_cliente", "Cliente"),
                "reason": convo.get("human_reason", ""),
                "last_message": last_msg,
                "channel": "WhatsApp" if sid.startswith("wa_") else "Web",
            })
    return jsonify(attention)


@app.route("/api/submit-prices", methods=["POST"])
@require_auth
def submit_prices():
    """Agent submits prices for a quote request."""
    data = request.json
    session_id = data.get("session_id")
    prices = data.get("prices", [])

    convo = load_conversation(session_id)
    if convo is None:
        return jsonify({"error": "Conversation not found"}), 404

    convo["prices_submitted"] = True
    convo["prices"] = prices
    convo["lead_status"] = "cotizado"

    # Generate the quotation response
    quotation = agent.generate_quotation(convo, prices)
    convo["quotation"] = quotation

    # Add quotation to conversation history so the AI knows it was sent
    convo["history"].append({
        "role": "assistant",
        "content": f"[SISTEMA: Se le envió esta cotización al cliente:]\n{quotation}\n\n[INSTRUCCIÓN CRÍTICA: La cotización YA fue entregada. A partir de ahora NUNCA generes ###QUOTE_REQUEST###. Si el cliente dice que le gusta, le interesa, o quiere reservar, responde: '¡Excelente elección! Te comunico con uno de nuestros agentes para finalizar tu reservación. Te contactará en breve.' Si quiere cambios, responde: 'Entendido, le pido a nuestro equipo que busque más opciones. Te avisamos pronto.' NUNCA vuelvas a generar JSON.]"
    })

    # Send quotation via WhatsApp if this is a WhatsApp conversation
    wa_number = convo.get("whatsapp_number")
    if wa_number:
        send_whatsapp_message(wa_number, quotation)
        base_url = request.host_url.rstrip("/")
        # Send download links for agent-attached files (provider PDFs, screenshots)
        for att in convo.get("attachments", []):
            att_url = f"{base_url}/api/download/{att['saved_name']}"
            send_whatsapp_message(wa_number, f"📎 {att['original_name']}:\n{att_url}")
        convo["wa_quotation_sent"] = True

    save_conversation(session_id, convo)
    return jsonify({"quotation": quotation})


@app.route("/api/update-status", methods=["POST"])
@require_auth
def update_status():
    """Agent updates the lead status of a conversation."""
    data = request.json
    session_id = data.get("session_id")
    status = data.get("status")
    if status not in ("nuevo", "cotizado", "reservado", "perdido"):
        return jsonify({"error": "Invalid status"}), 400
    convo = load_conversation(session_id)
    if convo is None:
        return jsonify({"error": "Conversation not found"}), 404
    convo["lead_status"] = status
    save_conversation(session_id, convo)
    return jsonify({"success": True})


@app.route("/api/delete-data", methods=["POST"])
@require_auth
def delete_data():
    """Delete all conversation data for a client (ARCO compliance)."""
    data = request.json
    session_id = data.get("session_id")
    convo = load_conversation(session_id)
    if convo is None:
        return jsonify({"error": "Conversation not found"}), 404

    # Send confirmation via WhatsApp before deleting
    wa_number = convo.get("whatsapp_number")
    if wa_number:
        send_whatsapp_message(wa_number, "Tus datos han sido eliminados de nuestro sistema. Si necesitas algo en el futuro, no dudes en contactarnos.")

    delete_conversation(session_id)
    return jsonify({"success": True})


@app.route("/transcript/<session_id>")
@require_auth
def transcript_page(session_id):
    """View full conversation transcript."""
    return render_template("transcript.html")


@app.route("/api/transcript/<session_id>", methods=["GET"])
@require_auth
def get_transcript(session_id):
    """Returns full conversation history."""
    convo = load_conversation(session_id)
    if convo is None:
        return jsonify({"error": "Not found"}), 404
    # Mark as handled when agent views the transcript
    if convo.get("needs_human") and not convo.get("human_handled"):
        convo["human_handled"] = True
        save_conversation(session_id, convo)
    quote_req = convo.get("quote_request", {})
    return jsonify({
        "session_id": session_id,
        "lead_status": convo.get("lead_status", "nuevo"),
        "client_name": quote_req.get("nombre_cliente", "Cliente"),
        "destino": quote_req.get("destino", ""),
        "whatsapp_number": convo.get("whatsapp_number", ""),
        "channel": "WhatsApp" if session_id.startswith("wa_") else "Web",
        "messages": [{"role": m["role"], "content": m["content"], "ts": m.get("ts")} for m in convo.get("history", [])],
    })


@app.route("/api/send-reply", methods=["POST"])
@require_auth
def send_reply():
    """Agent sends a direct message to the client."""
    data = request.json
    session_id = data.get("session_id")
    message = data.get("message", "").strip()
    if not message:
        return jsonify({"error": "Empty message"}), 400
    convo = load_conversation(session_id)
    if convo is None:
        return jsonify({"error": "Conversation not found"}), 404

    from datetime import datetime
    import pytz
    mexico_tz = pytz.timezone("America/Mexico_City")

    convo["history"].append({
        "role": "assistant",
        "content": f"[AGENTE] {message}",
        "ts": datetime.now(mexico_tz).isoformat(),
    })

    if session_id.startswith("wa_") and convo.get("whatsapp_number"):
        try:
            send_whatsapp_message(convo["whatsapp_number"], message)
        except Exception as e:
            log_error(session_id, "send_reply_error", str(e), {"message": message})
            save_conversation(session_id, convo)
            return jsonify({"error": "No se pudo enviar. La ventana de 24 horas puede haber expirado."}), 400

    save_conversation(session_id, convo)
    return jsonify({"success": True})


@app.route("/metrics")
@require_auth
def metrics_page():
    return render_template("metrics.html")


@app.route("/api/metrics", methods=["GET"])
@require_auth
def get_metrics():
    """Returns dashboard metrics."""
    convos = load_all_conversations()
    total = len(convos)
    by_status = {"nuevo": 0, "cotizado": 0, "reservado": 0, "perdido": 0}
    quotes_sent = 0
    destinations = {}
    quotes_by_date = {}

    for sid, convo in convos.items():
        status = convo.get("lead_status", "nuevo")
        by_status[status] = by_status.get(status, 0) + 1
        if convo.get("prices_submitted"):
            quotes_sent += 1
        dest = (convo.get("quote_request") or {}).get("destino", "")
        if dest:
            destinations[dest] = destinations.get(dest, 0) + 1
        req_at = convo.get("quote_requested_at", "")
        if req_at:
            date_key = req_at[:10]
            quotes_by_date[date_key] = quotes_by_date.get(date_key, 0) + 1

    top_destinations = sorted(destinations.items(), key=lambda x: -x[1])[:10]
    conversion = round(by_status["reservado"] / total * 100, 1) if total > 0 else 0
    daily = sorted(quotes_by_date.items())[-30:]

    return jsonify({
        "total": total,
        "by_status": by_status,
        "quotes_sent": quotes_sent,
        "conversion_rate": conversion,
        "top_destinations": [{"destino": d, "count": c} for d, c in top_destinations],
        "daily": [{"date": d, "count": c} for d, c in daily],
    })


UPLOAD_FOLDER = os.path.join(os.path.dirname(__file__), "uploads")
os.makedirs(UPLOAD_FOLDER, exist_ok=True)


@app.route("/api/upload-attachment/<session_id>", methods=["POST"])
@require_auth
def upload_attachment(session_id):
    """Agent uploads a file attachment for the client."""
    convo = load_conversation(session_id)
    if convo is None:
        return jsonify({"error": "Conversation not found"}), 404

    if "file" not in request.files:
        return jsonify({"error": "No file provided"}), 400

    file = request.files["file"]
    if file.filename == "":
        return jsonify({"error": "No file selected"}), 400

    # Save with session prefix to avoid collisions
    import uuid
    ext = os.path.splitext(file.filename)[1]
    safe_name = f"{session_id}_{uuid.uuid4().hex[:8]}{ext}"
    filepath = os.path.join(UPLOAD_FOLDER, safe_name)
    file.save(filepath)

    # Store attachment info in conversation
    if "attachments" not in convo:
        convo["attachments"] = []
    convo["attachments"].append({
        "original_name": file.filename,
        "saved_name": safe_name,
    })
    save_conversation(session_id, convo)

    return jsonify({"success": True, "filename": file.filename})


@app.route("/api/download/<filename>", methods=["GET"])
def download_attachment(filename):
    """Client downloads an attachment."""
    filepath = os.path.join(UPLOAD_FOLDER, filename)
    if not os.path.exists(filepath):
        return jsonify({"error": "File not found"}), 404

    # Find original name
    original_name = filename
    for convo in load_all_conversations().values():
        for att in convo.get("attachments", []):
            if att["saved_name"] == filename:
                original_name = att["original_name"]
                break

    return send_file(filepath, as_attachment=True, download_name=original_name)


@app.route("/api/get-quotation/<session_id>", methods=["GET"])
def get_quotation(session_id):
    """Client polls for their quotation and follow-up messages."""
    convo = load_conversation(session_id)
    if convo is None:
        return jsonify({"ready": False, "followup_messages": []})

    # Collect and clear pending follow-up messages
    followups = convo.pop("followup_messages", [])
    if followups:
        save_conversation(session_id, convo)

    if convo.get("quotation"):
        attachments = [
            {"name": att["original_name"], "url": f"/api/download/{att['saved_name']}"}
            for att in convo.get("attachments", [])
        ]
        return jsonify({"ready": True, "quotation": convo["quotation"], "followup_messages": followups, "attachments": attachments})
    return jsonify({"ready": False, "followup_messages": followups, "attachments": []})


@app.route("/api/quotation-pdf/<session_id>", methods=["GET"])
def quotation_pdf(session_id):
    """Generate and return a PDF of the quotation."""
    convo = load_conversation(session_id)
    if convo is None:
        return jsonify({"error": "Not found"}), 404

    if not convo.get("quotation"):
        return jsonify({"error": "No quotation yet"}), 404

    from fpdf import FPDF

    quote = convo.get("quote_request", {})
    prices = convo.get("prices", [])
    adultos = quote.get("adultos", 0)
    ninos = quote.get("ninos", 0)
    total_travelers = adultos + ninos

    pdf = FPDF()
    pdf.add_page()
    pdf.set_auto_page_break(auto=True, margin=15)

    # Header
    pdf.set_font("Helvetica", "B", 20)
    pdf.cell(0, 15, "VIAJES BUMERAN POLARIS", ln=True, align="C")
    pdf.set_font("Helvetica", "", 10)
    pdf.cell(0, 6, "Tu aventura comienza aqui", ln=True, align="C")
    pdf.ln(10)

    # Client info
    pdf.set_font("Helvetica", "B", 12)
    pdf.cell(0, 8, "COTIZACION", ln=True)
    pdf.set_draw_color(0, 117, 84)
    pdf.set_line_width(0.5)
    pdf.line(10, pdf.get_y(), 200, pdf.get_y())
    pdf.ln(5)

    pdf.set_font("Helvetica", "", 11)
    client_name = (quote.get("nombre_cliente", "Cliente") or "Cliente").strip().title()
    destino = (quote.get("destino", "") or "").strip().title()
    tipo = quote.get("tipo", "")

    from chat import TravelAgent
    fecha_ida = TravelAgent._format_date(quote.get("fecha_ida", ""))
    fecha_vuelta = TravelAgent._format_date(quote.get("fecha_vuelta", ""))

    info = [
        ("Cliente", client_name),
        ("Destino", destino),
        ("Fechas", f"{fecha_ida} al {fecha_vuelta}"),
        ("Viajeros", f"{adultos} adultos" + (f", {ninos} ninos" if ninos else "")),
        ("Tipo", tipo),
    ]
    if quote.get("preferencias") and quote["preferencias"].lower() not in ["ninguna", "no", "n/a", ""]:
        info.append(("Preferencias", quote["preferencias"]))

    for label, value in info:
        pdf.set_font("Helvetica", "B", 10)
        pdf.cell(40, 7, f"{label}:", 0)
        pdf.set_font("Helvetica", "", 10)
        pdf.cell(0, 7, str(value), ln=True)

    pdf.ln(8)

    # Options
    pdf.set_font("Helvetica", "B", 12)
    pdf.cell(0, 8, "OPCIONES", ln=True)
    pdf.set_draw_color(0, 117, 84)
    pdf.line(10, pdf.get_y(), 200, pdf.get_y())
    pdf.ln(5)

    for i, price in enumerate(prices, 1):
        hotel_pp = TravelAgent._parse_price(price.get("price_per_person", ""))
        flight_pp = TravelAgent._parse_price(price.get("flight_price", ""))
        total_pp = hotel_pp + flight_pp
        total_all = total_pp * total_travelers

        pdf.set_font("Helvetica", "B", 11)
        pdf.cell(0, 7, f"Opcion {i}", ln=True)

        pdf.set_font("Helvetica", "", 10)
        hotel_name = (price.get("hotel", "N/A") or "N/A").strip().title()
        pdf.cell(50, 6, "Hotel:", 0)
        pdf.cell(0, 6, hotel_name, ln=True)

        pdf.cell(50, 6, "Precio hotel por persona:", 0)
        pdf.cell(0, 6, TravelAgent._format_price(hotel_pp), ln=True)

        if price.get("flight_airline"):
            airline = (price["flight_airline"]).strip().title()
            pdf.cell(50, 6, "Vuelo:", 0)
            pdf.cell(0, 6, airline, ln=True)

        if flight_pp > 0:
            pdf.cell(50, 6, "Precio vuelo por persona:", 0)
            pdf.cell(0, 6, TravelAgent._format_price(flight_pp), ln=True)

        if total_pp > 0:
            pdf.set_font("Helvetica", "B", 10)
            pdf.cell(50, 6, "Total por persona:", 0)
            pdf.cell(0, 6, TravelAgent._format_price(total_pp), ln=True)
            pdf.cell(50, 7, f"TOTAL ({total_travelers} viajeros):", 0)
            pdf.cell(0, 7, TravelAgent._format_price(total_all), ln=True)

        if price.get("notes"):
            pdf.set_font("Helvetica", "I", 9)
            pdf.cell(50, 6, "Notas:", 0)
            pdf.cell(0, 6, price["notes"], ln=True)

        pdf.ln(5)

    # Footer
    pdf.ln(10)
    pdf.set_draw_color(0, 117, 84)
    pdf.line(10, pdf.get_y(), 200, pdf.get_y())
    pdf.ln(5)
    pdf.set_font("Helvetica", "I", 9)
    pdf.cell(0, 5, "Precios sujetos a disponibilidad. Cotizacion valida por 48 horas.", ln=True, align="C")
    pdf.cell(0, 5, "Viajes Bumeran Polaris - Tu aventura comienza aqui", ln=True, align="C")

    pdf_bytes = pdf.output()
    buffer = io.BytesIO(pdf_bytes)
    buffer.seek(0)

    filename = f"cotizacion_{client_name.replace(' ', '_')}_{destino.replace(' ', '_')}.pdf"
    return send_file(buffer, mimetype="application/pdf", as_attachment=True, download_name=filename)


if __name__ == "__main__":
    app.run(debug=True, port=5000)
