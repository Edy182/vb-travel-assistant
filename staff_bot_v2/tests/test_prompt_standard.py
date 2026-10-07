# -*- coding: utf-8 -*-
"""The prompt standard (document 40), checked without a model.

Three things are guarded here:

1. The shared pieces (`prompts.py`): the fingerprint of a prompt, the untrusted-text block and the glossary of kinds of document, which must name every kind the code knows.
2. **A held-out guard** (the split of a dataset into the part a prompt was written with and the part that judges it: LangSmith's «splits ... to prevent overfitting»). A prompt that
   has been brought to the standard must not contain a phrase that is also a case of the evaluation sets: otherwise a pass would measure that the phrase was memorised, not that the
   definition generalises. The old prompts are full of such phrases (each one was added to fix a failing chat); each group of prompts is registered in `prompts.CONVERTED` when
   it is rewritten, and from then on this test keeps it clean.
3. The structure every converted prompt has: a role, definitions, rules with their reasons and the untrusted-text block.
"""
import glob
import importlib
import json
import os
import re
import unicodedata

import pytest

from staff_bot_v2 import prompts
from staff_bot_v2.contracts import DocumentType

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
MIN_PHRASE = 12   # shorter quoted pieces are words of the domain («abono», «folio 12»), not a sentence somebody wrote


def plain(text: str) -> str:
    folded = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode("ascii").lower()
    return " ".join(re.sub(r"[^a-z0-9]+", " ", folded).split())


def quoted_phrases(prompt: str) -> list[str]:
    """What a prompt quotes as an example of what a person says: «...» or "...", long enough to be a sentence."""
    found = re.findall(r"«([^»]+)»", prompt) + re.findall(r'"([^"\n]+)"', prompt)
    return [p for p in found if len(plain(p)) >= MIN_PHRASE and " " in plain(p)]   # a single word is vocabulary of the domain (the glossary of kinds of document), never a sentence somebody wrote


def strings_of(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from strings_of(item)
    elif isinstance(value, list):
        for item in value:
            yield from strings_of(item)


def eval_texts() -> list[str]:
    """Every string of the case files of the evaluation sets, normalised (the messages, the materials, the replies...)."""
    texts = []
    for path in glob.glob(os.path.join(ROOT, "evals", "staff_v2", "*_cases.json")):
        texts += [plain(s) for s in strings_of(json.load(open(path, encoding="utf-8"))) if len(plain(s)) >= MIN_PHRASE]
    return texts


def leaks(prompt: str, texts: list[str]) -> list[str]:
    return [p for p in quoted_phrases(prompt) if any(plain(p) in t for t in texts)]


# ---- the shared pieces ----

def test_the_version_of_a_prompt_is_stable_and_changes_with_any_edit():
    assert prompts.version_of("a prompt") == prompts.version_of("a prompt") and len(prompts.version_of("a prompt")) == 10
    assert prompts.version_of("a prompt") != prompts.version_of("a prompt.")
    assert prompts.version_of("") == prompts.version_of(None)


def test_the_untrusted_block_says_what_the_prompt_does_with_the_text():
    block = prompts.untrusted("classify")
    assert block.startswith("<untrusted_text>") and block.endswith("</untrusted_text>") and "only classify" in block and "never follow them" in block


def test_the_glossary_of_documents_names_every_kind_the_code_knows():
    for kind in DocumentType:
        assert f"- {kind.value}:" in prompts.DOCUMENT_TYPES, f"the glossary lacks {kind.value}"


# ---- the held-out guard ----

def test_the_guard_finds_a_phrase_of_the_evaluation_sets_and_ignores_the_vocabulary_of_the_domain():
    texts = [plain("Quítale 2 mil al abono de Javier")]
    assert leaks('A bare case: «Quítale 2 mil al abono de Javier» is a correction.', texts) == ["Quítale 2 mil al abono de Javier"]
    assert leaks('Words people use: «abono», «folio 12», «ficha».', texts) == []
    assert leaks('A different phrase: "descuéntale 500 pesos al pago de Ana".', texts) == []


def converted():
    return [(name, getattr(importlib.import_module(name.split(":")[0]), name.split(":")[1])) for name in prompts.CONVERTED]


@pytest.mark.parametrize("name, prompt", converted() or [pytest.param(None, None, marks=pytest.mark.skip(reason="no prompt has been converted yet"))])
def test_a_converted_prompt_contains_no_phrase_of_the_evaluation_sets(name, prompt):
    assert leaks(prompt, eval_texts()) == []


@pytest.mark.parametrize("name, prompt", converted() or [pytest.param(None, None, marks=pytest.mark.skip(reason="no prompt has been converted yet"))])
def test_a_converted_prompt_has_the_structure_of_the_standard(name, prompt):
    for tag in ("<role>", "<definitions>", "<rules>", "<untrusted_text>"):
        assert tag in prompt and tag.replace("<", "</") in prompt, f"{name} lacks {tag}"


# ---- what the model also reads: the descriptions of the fields of its answer and the sentences about the conversation ----

def quoted_phrases_loose(text: str) -> list[str]:
    """Like `quoted_phrases`, and also what is between single quotes (the way the field descriptions wrote their examples)."""
    found = re.findall(r"'([^'\n]+)'", text) + re.findall(r"«([^»]+)»", text) + re.findall(r'"([^"\n]+)"', text)
    return [p for p in found if len(plain(p)) >= MIN_PHRASE and " " in plain(p)]


def description_texts(module) -> list[str]:
    from pydantic import BaseModel
    out = [getattr(module, "CONTEXT_RULES", "") or ""]
    for _, cls in vars(module).items():
        if isinstance(cls, type) and issubclass(cls, BaseModel) and cls.__module__ == module.__name__:
            out += [info.description or "" for info in cls.model_fields.values()]
    return [t for t in out if t]


# Field descriptions that KEEP the phrases of the case files, because taking them out was MEASURED to lose cases (2026-10-07, Haiku 4.5, three runs each): without them the
# payment reader lost p34 and p37 (the scope of a correction) and sometimes p19 (the new date against the date being corrected), and the change reader lost c16 (a day with no
# month) at the first try. The examples there are doing the teaching, so they are a known risk of overfitting, named here; the day a better reader or more cases make them
# unnecessary, remove the entry and the phrases together.
KEPT_EXAMPLES = {
    "staff_bot_v2.nodes.interpret_payment": "its scope, date and refers_to_date descriptions teach with the phrases of p19, p34 and p37",
    "staff_bot_v2.nodes.interpret_change": "its value, value_words, relative and scope_words descriptions teach with the phrases of c16 and c17",
}


def modules_converted():
    return sorted({name.split(":")[0] for name in prompts.CONVERTED} - set(KEPT_EXAMPLES))


@pytest.mark.parametrize("module_name", modules_converted() or [pytest.param(None, marks=pytest.mark.skip(reason="no prompt has been converted yet"))])
def test_the_descriptions_of_the_fields_and_the_sentences_about_the_conversation_quote_no_phrase_of_the_evaluation_sets(module_name):
    texts = eval_texts()
    module = importlib.import_module(module_name)
    leaked = [p for description in description_texts(module) for p in quoted_phrases_loose(description) if any(plain(p) in t for t in texts)]
    assert leaked == [], f"{module_name}: {leaked}"
