"""A page to look at every photo of the panel's background and mark the ones to remove.

    python scripts/photo_gallery.py [where to write the page, default: the Desktop]

It writes one self-contained HTML file (`fotos_del_panel.html`) that opens in the browser: a thumbnail per photo (loaded from Unsplash's CDN, so it needs the
internet), its number, photographer and a checkbox. The marks are kept in the browser, so the page can be closed and reopened. «Copiar los marcados» puts the
list of marked photos on the clipboard: that list is what gets removed from `frontend/public/atmosferas.json` (and added to `EXCLUDED` in
`scripts/build_atmospheres.py`, so a rebuild does not bring them back).
"""
import html
import json
import os
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
SOURCE = os.path.join(ROOT, "frontend", "public", "atmosferas.json")


def main() -> int:
    out_dir = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.expanduser("~"), "Desktop")
    photos = json.load(open(SOURCE, encoding="utf-8"))
    cards = []
    for n, p in enumerate(photos, 1):
        thumb = f"{p['u']}{'&' if '?' in p['u'] else '?'}w=520&h=340&q=70&auto=format&fit=crop&crop=entropy"
        big = f"{p['u']}{'&' if '?' in p['u'] else '?'}w=1920&q=80&auto=format&fit=crop"
        cards.append(
            f'<label class="card" data-id="{html.escape(p["i"])}">'
            f'<a href="{html.escape(big)}" target="_blank" rel="noopener" title="Ver grande"><img loading="lazy" src="{html.escape(thumb)}" alt=""></a>'
            f'<span class="meta"><b>#{n}</b> · {html.escape(p["a"])}'
            f'<span class="quit"><input type="checkbox"> quitar</span></span></label>'
        )
    page = f"""<!doctype html><html lang="es"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Fotos del panel</title>
<style>
body{{margin:0;font:15px system-ui,sans-serif;background:#0f1218;color:#e8eaf0}}
header{{position:sticky;top:0;z-index:5;display:flex;gap:12px;align-items:center;flex-wrap:wrap;padding:12px 20px;background:#0f1218ee;border-bottom:1px solid #ffffff22;backdrop-filter:blur(8px)}}
button{{font:inherit;padding:8px 14px;border-radius:8px;border:1px solid #ffffff44;background:#ffffff14;color:inherit;cursor:pointer}}
button:hover{{background:#ffffff26}}
.grid{{display:grid;grid-template-columns:repeat(auto-fill,minmax(250px,1fr));gap:14px;padding:20px}}
.card{{display:block;border-radius:12px;overflow:hidden;background:#1a1f29;border:2px solid transparent;cursor:pointer}}
.card img{{display:block;width:100%;height:170px;object-fit:cover}}
.card.marked{{border-color:#f43f5e;opacity:.55}}
.meta{{display:flex;justify-content:space-between;align-items:center;gap:8px;padding:8px 10px;font-size:13px}}
.quit{{display:flex;gap:6px;align-items:center;color:#f9a8b8}}
#lista{{width:100%;min-height:50px;background:#1a1f29;color:#e8eaf0;border:1px solid #ffffff22;border-radius:8px;padding:8px;font:12px monospace;display:none}}
</style></head><body>
<header><b>{len(photos)} fotos</b><span id="cuenta">0 marcadas para quitar</span>
<button id="copiar">Copiar los marcados</button><button id="limpiar">Desmarcar todo</button><span id="aviso"></span>
<textarea id="lista" readonly></textarea></header>
<div class="grid">{''.join(cards)}</div>
<script>
const CLAVE='fotos-del-panel-marcadas';
let marcadas=new Set(JSON.parse(localStorage.getItem(CLAVE)||'[]'));
const tarjetas=[...document.querySelectorAll('.card')];
function pintar(){{
  tarjetas.forEach(t=>{{const m=marcadas.has(t.dataset.id);t.classList.toggle('marked',m);t.querySelector('input').checked=m;}});
  document.getElementById('cuenta').textContent=marcadas.size+' marcadas para quitar';
  localStorage.setItem(CLAVE,JSON.stringify([...marcadas]));
}}
tarjetas.forEach(t=>t.querySelector('input').addEventListener('change',e=>{{e.target.checked?marcadas.add(t.dataset.id):marcadas.delete(t.dataset.id);pintar();}}));
document.getElementById('limpiar').onclick=()=>{{marcadas.clear();pintar();}};
document.getElementById('copiar').onclick=async()=>{{
  const texto=[...marcadas].join(', ');
  const caja=document.getElementById('lista');caja.style.display='block';caja.value=texto;
  try{{await navigator.clipboard.writeText(texto);document.getElementById('aviso').textContent='Copiado: pégalo en el chat';}}
  catch(e){{caja.select();document.getElementById('aviso').textContent='Copia el texto de la caja (Ctrl+C)';}}
}};
pintar();
</script></body></html>"""
    path = os.path.join(out_dir, "fotos_del_panel.html")
    open(path, "w", encoding="utf-8").write(page)
    print("written:", path, f"({len(photos)} photos)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
