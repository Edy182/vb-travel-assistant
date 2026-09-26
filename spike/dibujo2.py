import yaml
from typing_extensions import TypedDict
from staff_bot_gen import StaffBot

class Estado(TypedDict, total=False):
    entrada: str

spec = yaml.safe_load(open("staff_bot.yml", encoding="utf-8"))
nodos = [n["name"] for n in spec["nodes"]]
condiciones = [e["condition"] for e in spec["edges"] if "condition" in e]
impl = [(n, (lambda s: {})) for n in nodos] + [(c, (lambda s: "x")) for c in condiciones]
app = StaffBot(state_schema=Estado, impl=impl).compile()
print(app.get_graph().draw_mermaid())
