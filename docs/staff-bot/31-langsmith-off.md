# LangSmith wrapped, off by default (2026-09-28)

Document 21, slice 0, task 7b. Executes document 23's proposal ("design so it can be turned on, don't
turn it on yet"). Code in `staff_bot_v2/llm.py`.

## What it does, in one sentence
The three provider clients (`AnthropicAdapter`, `OpenAIAdapter`, `GoogleAdapter`) are ALWAYS wrapped
with `wrap_anthropic`/`wrap_openai`/`wrap_gemini` from `langsmith`. What turns on or off whether they actually send anything
to LangSmith is the `LANGSMITH_TRACING` environment variable -- there's no need to touch this file the day it should be
measured, just as document 23 asked.

## Verified, not just read: the wrapper is harmless when off
`langsmith.utils.tracing_is_enabled()` checks `LANGSMITH_TRACING`/`LANGSMITH_TRACING_V2` and returns `False` if they aren't
set -- without that, the code that sends the trace never runs. It was tested with document 29's three real calls,
now with the wrapper in place and without the variable: **all three providers gave exactly the same
result as before wrapping.** It's not an inference from the docs, it's the same test repeated with and
without the wrapper.

## Real bug found by actually wrapping, not in the documentation
`langsmith` 0.14.1 (the most recent published version) wraps `client.completions.create` without checking it
exists. `anthropic` 1.8.0 no longer has that old API ("Text Completions") -- `wrap_anthropic(client)` blows up with
`AttributeError: 'Anthropic' object has no attribute 'completions'` on construction, always, whether or not
`LANGSMITH_TRACING` is set.

**Minimal patch:** before wrapping, if the client has no `.completions`, a fake one is attached
(`_NoCompletions`, which only raises `NotImplementedError` if anyone calls it -- it never happens, nothing in this project
uses that API). `wrap_anthropic` wraps it without blowing up and moves on. Tested: it constructs cleanly, and a
real call through `client.messages.create` keeps working identically.

`test_adapters_build_with_langsmith_wrapped_without_calling_anyone` (staff_bot_v2/tests/test_llm.py,
$0) leaves this as a regression test: if a future version of `langsmith` or `anthropic` breaks this
combination again, it's caught here, without having to call anyone for real to discover it.

## `wrap_gemini` is in beta, per the library itself
`langsmith` emits `LangSmithBetaWarning` when using it. It's used anyway -- it's the only thing the official docs
offer for this provider, and in any case it sends nothing as long as `LANGSMITH_TRACING` stays off.

## What's still unresolved (already noted in document 23, not new here)
Privacy: a trace from this bot carries client names, phone numbers and sometimes the text of an itinerary, and
cloud LangSmith stores it outside our own infrastructure. Not reviewed here -- reviewed before
turning on `LANGSMITH_TRACING` with real client data, not before (document 23, point 4).

## Where it comes from
Official: the installed source code of `langsmith` (`langsmith/wrappers/_anthropic.py`,
`langsmith/utils.py::tracing_is_enabled`) and that of `anthropic` 1.8.0, read directly, not assumed. The
`completions` bug and its patch come from the real call that blew up, not from a guide.
