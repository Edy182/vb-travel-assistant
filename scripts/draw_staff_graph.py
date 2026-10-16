"""Draws the whole staff bot graph FROM THE CODE (2026-10-16, Edgar: «el grafo completo de la app, todo el código pero en visual»).

`python scripts/draw_staff_graph.py` writes `docs/staff-bot/diagramas/grafo-generado.html`: the compiled turn graph exactly as `staff_bot_v2.turn.make_turn_graph` builds it, in two views (the subgraphs as boxes, and with every subgraph opened).
Unlike the hand-made diagrams in the same folder it cannot go stale: run it again after changing the graph. Nothing is called (no model, no database): the graph is only compiled, with placeholders for the adapters.
The page loads mermaid from a CDN, so it needs a connection when opened.
"""
import os
import sys
from datetime import date
from html import escape
from types import SimpleNamespace

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from staff_bot_v2.turn import make_turn_graph  # noqa: E402

OUT = os.path.join(ROOT, "docs", "staff-bot", "diagramas", "grafo-generado.html")
MERMAID = "https://cdn.jsdelivr.net/npm/mermaid@10.9.1/dist/mermaid.min.js"

PAGE = """<!doctype html>
<html lang="es"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Grafo del bot, generado del código</title>
<style>
:root {{ --bg:#fff; --fg:#1a1a1a; --muted:#666; --line:#d8d8d8; }}
@media (prefers-color-scheme: dark) {{ :root {{ --bg:#16181d; --fg:#e8e8e8; --muted:#9aa0a6; --line:#3a3d44; }} }}
body {{ margin:0; padding:16px; background:var(--bg); color:var(--fg); font:15px/1.5 system-ui, sans-serif; }}
h1 {{ font-size:20px; margin:0 0 4px; }} h2 {{ font-size:16px; margin:28px 0 6px; }}
p {{ color:var(--muted); margin:4px 0 12px; max-width:70ch; }}
.diagram {{ overflow:auto; border:1px solid var(--line); border-radius:8px; padding:12px; }}
</style></head><body>
<h1>Grafo del bot, generado del código</h1>
<p>Sale de <code>make_turn_graph</code> tal como está en el repositorio ({today}): {top_nodes} nodos y {top_edges} conexiones arriba, {deep_nodes} nodos con los subgrafos abiertos. Se regenera con <code>python scripts/draw_staff_graph.py</code>.</p>
<h2>Resumen (los subgrafos como cajas)</h2>
<div class="diagram"><pre class="mermaid">
{summary}
</pre></div>
<h2>Detalle (cada subgrafo abierto)</h2>
<div class="diagram"><pre class="mermaid">
{detail}
</pre></div>
<script src="{mermaid}"></script>
<script>mermaid.initialize({{ startOnLoad: true, securityLevel: "loose", flowchart: {{ useMaxWidth: false }} }});</script>
</body></html>
"""


def compiled_graph():
    placeholder = SimpleNamespace(provider="none", model="none")   # nothing is called: the graph is only compiled
    return make_turn_graph(lambda: None, placeholder, None, base_url="https://example.test").compile()


def main() -> None:
    graph = compiled_graph()
    summary, detail = graph.get_graph(xray=False), graph.get_graph(xray=True)
    html = PAGE.format(today=date.today().isoformat(), top_nodes=len(summary.nodes), top_edges=len(summary.edges), deep_nodes=len(detail.nodes),
                       summary=escape(summary.draw_mermaid(), quote=False), detail=escape(detail.draw_mermaid(), quote=False), mermaid=MERMAID)
    with open(OUT, "w", encoding="utf-8") as handle:
        handle.write(html)
    print(f"written {os.path.relpath(OUT, ROOT)}: {len(summary.nodes)} nodes (summary), {len(detail.nodes)} (detail)")


if __name__ == "__main__":
    main()
