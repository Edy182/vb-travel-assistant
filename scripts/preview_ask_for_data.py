"""Opens a local page that shows what `ask_for_data` says and how it is wired.

    python scripts/preview_ask_for_data.py

For whoever reviews the wording (Edgar, Gisela): every question the bot can ask
is drawn as the salesperson would see it in WhatsApp, built by the REAL code
(so it can't drift from what is sent). Next to it is the graph LangGraph draws
from the same code. The texts live in `staff_bot_v2/nodes/ask_for_data.py`
(`_first_line`, `_reask_line`, `hold_message`); change them there and run this
again. Nothing is sent anywhere: it only writes an HTML file and opens it.
"""
import html
import os
import sys
import tempfile
import webbrowser

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)

from staff_bot_v2.nodes.ask_for_data import (  # noqa: E402
    Option, QuestionKind, build_question, hold_message, make_ask_for_data,
)

OPERATIONS = [Option("1", "Marisol Ruiz", "Cancún"), Option("2", "Julián Rivas Carmona", "Japón"),
              Option("3", "Fernando Zapata Burgos", "Punta Cana")]
TYPES = [Option(v, label) for v, label in [
    ("itinerary", "Itinerario"), ("quote", "Cotización"), ("voucher", "Voucher"),
    ("payment_proof", "Comprobante de pago"), ("id_document", "Identificación"),
    ("passport", "Pasaporte"), ("other", "Otro")]]
VOUCHERS = [Option("10", "voucher_riu.pdf", "12 sep 2026"), Option("11", "voucher_hotel_2.pdf", "20 sep 2026")]

SCENES = [
    ("1. Un archivo sin dueño: ¿de quién es? (pocas ventas posibles: botones)",
     build_question(QuestionKind.WHICH_OPERATION, {"file_name": "itinerario_japon.pdf"}, OPERATIONS, question_id=1)),
    ("2. Una foto sin nombre útil: ¿qué tipo de documento es? (varias opciones: lista)",
     build_question(QuestionKind.DOCUMENT_TYPE, {"file_name": "IMG-20261003-WA0012.jpg"}, TYPES, question_id=2)),
    ("3. Piden un voucher y hay dos: ¿cuál te mando?",
     build_question(QuestionKind.WHICH_DOCUMENT, {"type_label": "vouchers", "client": "Julián Rivas"}, VOUCHERS,
                    question_id=3)),
    ("4. Demasiadas opciones (más de 10): pide acotar en vez de mostrar una lista cortada",
     build_question(QuestionKind.WHICH_OPERATION, {"file_name": "itin.pdf"},
                    [Option(str(i), f"Cliente {i}", "") for i in range(12)], question_id=4)),
    ("5. No se entendió la respuesta (1.ª repregunta): otras palabras, sin repetir el resumen",
     build_question(QuestionKind.WHICH_OPERATION, {"file_name": "itinerario_japon.pdf"}, OPERATIONS,
                    question_id=1, attempt=1)),
    ("6. Sigue sin entenderse (2.ª repregunta)",
     build_question(QuestionKind.WHICH_OPERATION, {"file_name": "itinerario_japon.pdf"}, OPERATIONS,
                    question_id=1, attempt=2)),
    ("7. Ya no se repregunta: queda en espera, no se descarta",
     [hold_message({"file_name": "itinerario_japon.pdf"})]),
]


def bubble(message) -> str:
    body = html.escape(message.body).replace("\n", "<br>")
    extra = ""
    if message.type == "buttons":
        extra = "".join(f'<div class="btn">{html.escape(b.label)}</div>' for b in message.buttons)
    elif message.type == "list":
        rows = "".join(f'<div class="row"><b>{html.escape(r.label)}</b><br><small>{html.escape(r.description)}</small></div>'
                       for r in message.rows)
        extra = f'<div class="btn">☰ {html.escape(message.button)}</div><div class="rows">{rows}</div>'
    return f'<div class="bubble">{body}</div>{extra}'


def main() -> None:
    scenes = "".join(
        f'<section><h3>{html.escape(title)}</h3><div class="chat">{"".join(bubble(m) for m in messages)}</div></section>'
        for title, messages in SCENES)
    mermaid = make_ask_for_data(lambda: None).compile().get_graph().draw_mermaid()
    page = f"""<!doctype html><html lang="es"><head><meta charset="utf-8"><title>Preguntas del bot</title>
<style>
body {{ font-family: system-ui, sans-serif; background:#f4f1ea; margin:0; padding:24px; color:#222; }}
h1 {{ margin-top:0 }} .cols {{ display:grid; grid-template-columns: minmax(340px, 480px) 1fr; gap:32px; align-items:start; }}
section {{ margin-bottom:22px }} h3 {{ font-size:14px; margin:0 0 8px; color:#444 }}
.chat {{ background:#e5ddd5; padding:14px; border-radius:12px }}
.bubble {{ background:#fff; padding:9px 12px; border-radius:10px; max-width:88%; box-shadow:0 1px 1px #0002; line-height:1.35 }}
.btn {{ background:#fff; color:#0a7cff; text-align:center; padding:8px; margin-top:4px; max-width:88%; border-radius:10px; box-shadow:0 1px 1px #0002; font-size:14px }}
.rows {{ background:#fff; margin-top:4px; max-width:88%; border-radius:10px; box-shadow:0 1px 1px #0002; font-size:13px }}
.row {{ padding:7px 12px; border-top:1px solid #eee }} .row:first-child {{ border-top:0 }}
.note {{ background:#fff; padding:12px 16px; border-radius:10px; margin-bottom:16px; font-size:14px; line-height:1.45 }}
.graph {{ background:#fff; padding:16px; border-radius:12px }}
</style></head><body>
<h1>Así pregunta el bot cuando le falta algo</h1>
<div class="note">Cada burbuja la arma el código real. Si quieres cambiar una frase, está en
<code>staff_bot_v2/nodes/ask_for_data.py</code> (funciones <code>_first_line</code>, <code>_reask_line</code> y
<code>hold_message</code>). Los botones de WhatsApp aceptan 20 letras y las filas de una lista 24: los nombres más
largos se cortan con «…».</div>
<div class="cols"><div>{scenes}</div>
<div><h3>El grafo que LangGraph dibuja del código</h3><div class="note">Las líneas punteadas son decisiones:
después de leer la respuesta, o termina, o repregunta, o la deja en espera. La pausa ocurre en <b>ask</b>.</div>
<div class="graph"><pre class="mermaid">{html.escape(mermaid)}</pre></div></div></div>
<script type="module">import mermaid from "https://cdn.jsdelivr.net/npm/mermaid@11/dist/mermaid.esm.min.mjs"; mermaid.initialize({{startOnLoad:true}});</script>
</body></html>"""
    path = os.path.join(tempfile.gettempdir(), "ask_for_data_preview.html")
    with open(path, "w", encoding="utf-8") as f:
        f.write(page)
    print("Preview written to:", path)
    webbrowser.open("file:///" + path.replace("\\", "/"))


if __name__ == "__main__":
    main()
