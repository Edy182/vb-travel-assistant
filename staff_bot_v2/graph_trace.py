"""Node spans for Langfuse's «Agent Graphs» view (2026-10-16): a LangChain-core callback handler, written here instead of Langfuse's own `langfuse.langchain.CallbackHandler`, because that one imports the whole `langchain` package and this
project does not use LangChain (only `langgraph`, which brings `langchain-core`). Langfuse infers the graph of a trace from observations whose type is not `span`, `event` or `generation` (its documentation), so each node of the turn graph
becomes an observation of type `chain`, nested under its parent node (a subgraph is a node that contains nodes) and ultimately under the `turn` span (`observability.turn`).

Only the nodes are recorded (the internal runnables of LangGraph are skipped), and the state a node receives and returns is turned into plain JSON first, so what is sent goes through `observability.mask`.
LangChain does not raise a handler's error into the run (`raise_error = False`), and every method here is wrapped as well: it can cost a span, never an answer.
"""
from __future__ import annotations

import json
import logging

from langchain_core.callbacks import BaseCallbackHandler

log = logging.getLogger("staff_bot_v2.graph_trace")
MAX_CHARS = 4000   # per field: a node's state can hold long texts, and the free plan counts units, not size, but the page stays readable


def plain(value):
    """The state as plain JSON (a dataclass or a Decimal would skip the mask otherwise), each long string cut."""
    try:
        data = json.loads(json.dumps(value, default=repr))
    except Exception:
        return repr(value)[:MAX_CHARS]

    def cut(item):
        if isinstance(item, str):
            return item if len(item) <= MAX_CHARS else item[:MAX_CHARS] + "…"
        if isinstance(item, dict):
            return {key: cut(inner) for key, inner in item.items()}
        if isinstance(item, list):
            return [cut(inner) for inner in item]
        return item
    return cut(data)


class NodeTracer(BaseCallbackHandler):
    raise_error = False

    def __init__(self, root):
        self._root = root          # the open `turn` observation
        self._parents: dict = {}   # run_id -> parent_run_id, for every run (the nearest recorded ancestor is looked up through it)
        self._open: dict = {}      # run_id -> the observation of a node that is running

    def _ancestor(self, run_id):
        while run_id is not None:
            if run_id in self._open:
                return self._open[run_id]
            run_id = self._parents.get(run_id)
        return self._root

    def on_chain_start(self, serialized, inputs, *, run_id, parent_run_id=None, metadata=None, name=None, **kwargs):
        try:
            self._parents[run_id] = parent_run_id
            node = (metadata or {}).get("langgraph_node")
            if not node or name != node:   # only the nodes themselves, not the runnables inside them
                return
            self._open[run_id] = self._ancestor(parent_run_id).start_observation(
                as_type="chain", name=node, input=plain(inputs), metadata={"step": (metadata or {}).get("langgraph_step")})
        except Exception:
            log.warning("graph trace: a node could not be opened", exc_info=True)

    def _close(self, run_id, **update):
        observation = self._open.pop(run_id, None)
        if observation is None:
            return
        try:
            observation.update(**update)
            observation.end()
        except Exception:
            log.warning("graph trace: a node could not be closed", exc_info=True)

    def on_chain_end(self, outputs, *, run_id, **kwargs):
        self._close(run_id, output=plain(outputs))

    def on_chain_error(self, error, *, run_id, **kwargs):
        self._close(run_id, level="ERROR", status_message=type(error).__name__)
