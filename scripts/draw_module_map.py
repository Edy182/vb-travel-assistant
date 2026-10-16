"""The map of the bot's code: which module uses which (2026-10-16, Edgar: «todo el código de la app pero en grafos»).

`python scripts/draw_module_map.py` reads every `import` of `staff_bot_v2/` (the tests are left out) and writes `docs/staff-bot/diagramas/mapa-de-modulos.html`: an overview by AREA (the areas are named below by hand, a module that is not named goes to «Otros»), one detail
diagram per area (its modules, what they use of each other, and which other areas they depend on) and the modules most used. It reads the code with `ast`, calls nothing and needs nothing installed; run it again after the code changes. The map shows
`import` lines, not function calls: a module that is imported inside a function (to avoid a cycle) counts as well. The page loads mermaid from a CDN, so it needs a connection when opened.
"""
import ast
import os
from collections import Counter, defaultdict
from datetime import date
from html import escape

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PACKAGE = os.path.join(ROOT, "staff_bot_v2")
OUT = os.path.join(ROOT, "docs", "staff-bot", "diagramas", "mapa-de-modulos.html")
MERMAID = "https://cdn.jsdelivr.net/npm/mermaid@10.9.1/dist/mermaid.min.js"

AREAS = {
    "WhatsApp (entrada y salida)": "webhook inbound outbound twilio_content twilio_media meta_probe voice respond wording runner service heartbeat alerts",
    "Núcleo del turno": "turn understand contracts focus gate shortcuts read_context which_pending classify_request ask_for_data confirm drafts permissions compose_clarification common",
    "Modelos, costo y observabilidad": "llm prompts spend observability graph_trace message_cost",
    "Registrar y convertir": "register_flow register_agent registration operation_data alternatives convert_operation write_operation check_duplicate check_permission prepare_material read_material read_page_brand open_link links transcribe_document",
    "Consultar": "query_flow query_agent query_tools plan_query compose_answer answer_general answer_from_document verify_figures summaries find_operation",
    "Cambiar y cancelar": "change_flow change_agent cancel_agent change_tools interpret_change interpret_reason",
    "Pagos": "payment_flow payment_agent payment_tools interpret_payment",
    "Documentos": "documents documents_flow documents_agent chat_upload classify_file choose_document interpret_document_request prepare_delivery record_delivery read_document save_document download_links storage",
    "Recordatorios y avisos": "reminder_flow reminder_agent reminder_tools interpret_reminder resolve_when notify notice_flow duckling",
    "Proveedores": "supplier_flow supplier_agent supplier_tools interpret_supplier resolve_supplier",
    "Panel, acceso y base de datos": "panel_api panel_auth panel_edit tenancy provision schema dev maintenance rates",
}
AREA_OF = {module: area for area, names in AREAS.items() for module in names.split()}
OTHER = "Otros"


def modules() -> dict[str, str]:
    """module name (`turn`, `nodes.gate`) -> path of its file."""
    found = {}
    for folder, _, files in os.walk(PACKAGE):
        if "tests" in folder.split(os.sep) or "__pycache__" in folder:
            continue
        for name in files:
            if name.endswith(".py") and name != "__init__.py":
                path = os.path.join(folder, name)
                found[os.path.relpath(path, PACKAGE)[:-3].replace(os.sep, ".")] = path
    return found


def short(name: str) -> str:
    return name.split(".")[-1]


def imports_of(path: str, known: set[str]) -> set[str]:
    """The modules of the package that a file imports (anywhere in it, also inside functions)."""
    tree = ast.parse(open(path, encoding="utf-8").read())
    used = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            base = node.module
            if base == "staff_bot_v2" or base == "staff_bot_v2.nodes":
                prefix = "" if base == "staff_bot_v2" else "nodes."
                for alias in node.names:
                    if prefix + alias.name in known:
                        used.add(prefix + alias.name)
            elif base.startswith("staff_bot_v2."):
                inner = base[len("staff_bot_v2."):]
                if inner in known:
                    used.add(inner)
                for alias in node.names:   # `from staff_bot_v2.nodes.x import y` is the module x; `from staff_bot_v2.nodes import x` is handled above
                    if f"{inner}.{alias.name}" in known:
                        used.add(f"{inner}.{alias.name}")
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.startswith("staff_bot_v2."):
                    inner = alias.name[len("staff_bot_v2."):]
                    if inner in known:
                        used.add(inner)
    return used


def area(module: str) -> str:
    return AREA_OF.get(short(module), OTHER)


def node_id(module: str) -> str:
    return "m_" + module.replace(".", "_")


def diagrams(edges: dict[str, set[str]]):
    by_area = defaultdict(list)
    for module in edges:
        by_area[area(module)].append(module)
    between = Counter()
    for source, targets in edges.items():
        for target in targets:
            if area(source) != area(target):
                between[(area(source), area(target))] += 1
    ids = {name: f"a{i}" for i, name in enumerate(sorted(by_area))}
    overview = ["flowchart LR"] + [f'  {ids[name]}["{name}<br/>{len(mods)} módulos"]' for name, mods in sorted(by_area.items())]
    overview += [f"  {ids[a]} -->|{count}| {ids[b]}" for (a, b), count in sorted(between.items())]
    details = {}
    for name, mods in sorted(by_area.items()):
        lines = ["flowchart LR", f'  subgraph inside["{name}"]']
        lines += [f'    {node_id(m)}["{short(m)}"]' for m in sorted(mods)]
        lines.append("  end")
        outside = defaultdict(set)
        for source in sorted(mods):
            for target in sorted(edges[source]):
                if target in mods:
                    lines.append(f"  {node_id(source)} --> {node_id(target)}")
                else:
                    outside[area(target)].add(source)
        for other, sources in sorted(outside.items()):
            lines.append(f'  x_{ids[other]}(["{other}"])')
            lines += [f"  {node_id(source)} -.-> x_{ids[other]}" for source in sorted(sources)]
        details[name] = "\n".join(lines)
    return "\n".join(overview), details, by_area


def main() -> None:
    files = modules()
    known = set(files)
    edges = {module: imports_of(path, known) - {module} for module, path in files.items()}
    overview, details, by_area = diagrams(edges)
    used_by = Counter(target for targets in edges.values() for target in targets)
    top_used = used_by.most_common(12)
    top_users = sorted(((len(targets), module) for module, targets in edges.items()), reverse=True)[:8]
    sections = "".join(f'<h2>{escape(name)} ({len(by_area[name])} módulos)</h2><p>Línea continua: lo usa dentro del área. Punteada: depende de otra área.</p><div class="diagram"><pre class="mermaid">\n{escape(text, quote=False)}\n</pre></div>'
                       for name, text in details.items())
    used_rows = "".join(f"<tr><td>{escape(module)}</td><td>{area(module)}</td><td>{count}</td></tr>" for module, count in top_used)
    user_rows = "".join(f"<tr><td>{escape(module)}</td><td>{area(module)}</td><td>{count}</td></tr>" for count, module in top_users)
    page = f"""<!doctype html>
<html lang="es"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Mapa de módulos del bot</title>
<style>
:root {{ --bg:#fff; --fg:#1a1a1a; --muted:#666; --line:#d8d8d8; }}
@media (prefers-color-scheme: dark) {{ :root {{ --bg:#16181d; --fg:#e8e8e8; --muted:#9aa0a6; --line:#3a3d44; }} }}
body {{ margin:0; padding:16px; background:var(--bg); color:var(--fg); font:15px/1.5 system-ui, sans-serif; }}
h1 {{ font-size:20px; margin:0 0 4px; }} h2 {{ font-size:16px; margin:28px 0 6px; }}
p {{ color:var(--muted); margin:4px 0 12px; max-width:72ch; }}
.diagram {{ overflow:auto; border:1px solid var(--line); border-radius:8px; padding:12px; }}
table {{ border-collapse:collapse; }} td, th {{ border-bottom:1px solid var(--line); padding:4px 14px 4px 0; text-align:left; }}
</style></head><body>
<h1>Mapa de módulos del bot, generado del código</h1>
<p>{len(files)} módulos de <code>staff_bot_v2</code> ({date.today().isoformat()}), agrupados en {len(by_area)} áreas. Cada flecha es un <code>import</code>. Se regenera con <code>python scripts/draw_module_map.py</code>. Los números del resumen son cuántos imports van de un área a otra.</p>
<h2>Resumen por áreas</h2>
<div class="diagram"><pre class="mermaid">
{escape(overview, quote=False)}
</pre></div>
{sections}
<h2>Los módulos más usados por otros</h2>
<table><tr><th>módulo</th><th>área</th><th>lo importan</th></tr>{used_rows}</table>
<h2>Los que más módulos usan</h2>
<table><tr><th>módulo</th><th>área</th><th>importa</th></tr>{user_rows}</table>
<script src="{MERMAID}"></script>
<script>mermaid.initialize({{ startOnLoad: true, securityLevel: "loose", maxTextSize: 500000, maxEdges: 3000, flowchart: {{ useMaxWidth: false }} }});</script>
</body></html>
"""
    with open(OUT, "w", encoding="utf-8") as handle:
        handle.write(page)
    unmapped = sorted(short(m) for m in by_area.get(OTHER, []))
    print(f"written {os.path.relpath(OUT, ROOT)}: {len(files)} modules, {sum(len(t) for t in edges.values())} imports, {len(by_area)} areas; unmapped: {unmapped}")


if __name__ == "__main__":
    main()
