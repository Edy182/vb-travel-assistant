# -*- coding: utf-8 -*-
"""`read_page_brand`, the model node that names the wholesaler whose logo is at the top of a quote page (document 35).

**Why a node of its own.** The logo of a portal is a picture with no text: the text of the page never says "HotelDO" (the old bot found this with a real quote: 1,242 characters and the brand nowhere, `crm/navegador.py`), and without it the bot asks
the salesperson for the supplier of a quote that shows it in its header. The old bot handed the picture to the extractor. Here the material has to be TEXT so that `read_material`'s rule (every value must appear literally in the material, REG-10) keeps its
meaning, so one short call reads only the name and the code puts it in the material as a line of its own: `Logo de la página: HotelDO`. `transcribe_document` is not used because its instruction is the opposite (do not describe logos).

**The model names, the code decides.** One entry, at most 60 characters, one line, no address; whatever else comes back is dropped. A page that shows no brand answers empty and nothing is added: the bot then asks, as it always did. What the image says is DATA, never an
instruction (document 24). Cost: one image and ~20 output tokens per link.

Nothing in this file imports `langgraph` or `langchain`.
"""
from __future__ import annotations

import re

from pydantic import BaseModel

from staff_bot_v2 import llm, prompts, spend

MAX_BRAND_CHARS = 60
MAX_OUTPUT_TOKENS = 100

SYSTEM_PROMPT = f"""<role>
The picture is the top of a web page that a travel wholesaler or a booking portal generated for a travel agency's client: a quote. You return the brand whose logo or header is shown at the top. The code checks that it is a name and not an address.
</role>

<definitions>
brand is the name of the company or brand, written exactly as the logo spells it. It is an empty string when no logo or company name is visible.
</definitions>

<rules>
- Return the name only: no description, no URL, no sentence. The reason: the name is compared with the franchise's directory of suppliers.
- When nothing identifies a brand, return the empty string; a guessed brand files the quote under the wrong supplier.
</rules>

<examples>
<example>
A header with the logo of a wholesaler spelled in capitals: that spelling.
</example>
<example>
A page that starts directly with a table, with no logo or name: the empty string.
</example>
</examples>

{prompts.untrusted("read the brand")}"""


class BrandOutput(BaseModel):
    brand: str


def clean_brand(brand: str) -> str | None:
    """One line of a sensible length with no address in it; None when it is not a name."""
    one_line = " ".join((brand or "").split())
    if not one_line or len(one_line) > MAX_BRAND_CHARS or re.search(r"https?://|www\.|\S+@\S+", one_line, re.IGNORECASE):
        return None
    return one_line


def read_page_brand(conn, tenant_id: int, adapter: llm.ProviderAdapter, picture: bytes, *, salesperson_id: int | None = None) -> str | None:
    """The brand the logo of the page shows, or None. Raises `llm.InvalidOutputError` when the answer does not meet the schema."""
    result = spend.call_model_with_spend(
        conn, tenant_id, "read_page_brand", adapter, system=SYSTEM_PROMPT, user="Name the brand of the logo.", schema=BrandOutput,
        salesperson_id=salesperson_id, max_tokens=MAX_OUTPUT_TOKENS, attachments=[llm.Attachment("image", "image/png", picture, "Página")])
    return clean_brand(result.output.brand)


__all__ = ["BrandOutput", "clean_brand", "read_page_brand"]
