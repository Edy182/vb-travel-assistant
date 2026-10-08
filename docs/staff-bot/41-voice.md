# 41. Voice: the bot listens (design, 2026-10-07)

**Status: design, nothing built.** Edgar asked (2026-10-07) to design the ability to understand voice notes. Today the webhook answers a voice note with «Todavía no entiendo audios» (`webhook.py`, `AUDIO_NOT_UNDERSTOOD`). The decisions of document 05 section 14 (point 1) and document 06 («Audio as an input channel», confirmed by Edgar) still hold; this document completes them with the practice checked on 2026-10-07 and names what Edgar must decide.

## What is already decided (documents 05 and 06)

Audio is a CHANNEL, not a request: any of the 12 requests can arrive dictated. One step BEFORE the graph, together with joining the burst: the voice note is downloaded, transcribed, and the graph receives text marked `source: audio` (the router already has the `channel_source` and prefers «unclear» when a key word of a transcription is doubtful). The audio is NOT stored. The confirmation summary repeats the names, amounts and dates understood. The Anthropic models take images and PDFs, not audio (checked 2026-09-26), so a speech-to-text service is separate.

## What the practice adds (sources opened 2026-10-07)

- **The format.** WhatsApp sends voice notes as `audio/ogg` (Opus). The [Twilio tutorial for WhatsApp and OpenAI speech to text](https://twilio.com/blog/transcribe-audio-messages-with-twilio-whatsapp-and-openai-speech-to-text) says OpenAI's older API does not accept ogg, so the file is converted to wav with FFmpeg first; the media of the webhook is downloaded with Basic Auth (our `TwilioMediaFetcher` already does it). **Whether each candidate accepts ogg/opus directly is not stated in the pages read: it is the first thing to test.**
- **Not inside the webhook.** Twilio's webhook times out at 15 seconds. We already store the message in the inbox and the worker processes it later, so the transcription belongs in the worker, before the graph.
- **The risk is in names, numbers and negations.** The practice for transcripts says to check first the elements that drive an action: [names, numbers, dates and negations, with a custom vocabulary of the expected terms](https://gotranscript.com/en/blog/common-ai-transcription-mistakes-how-to-catch-them). Our code already refuses a value whose words are not in the message, and a write is confirmed with a summary; what is new is that the message itself can be a wrong transcription.
- **Context to the recogniser.** [GPT Transcribe](https://www.digitalapplied.com/blog/openai-gpt-transcribe-stt-model-comparison-2026) takes a `prompt` and a `keywords` list; [Deepgram Nova-3](https://convertaudiototext.com/blog/deepgram-nova-3-explained) takes up to 100 key terms and gives word-level confidence. We know exactly which words to expect: the franchise's client names, suppliers and destinations are in the database.

## Candidates (prices and accuracy are the vendors' or a benchmark's, not ours)

| | price | notes |
|---|---|---|
| GPT Transcribe | $0.0045 a minute | prompt and keywords; AA-WER 3.3 % in a benchmark; formats and confidence not stated |
| Deepgram Nova-3 | $0.0043 a minute (batch) | up to 100 key terms; word-level confidence; Latin American Spanish and formats not stated |
| Soniox | about $0.10 an hour | a vendor's own comparison claims 1.25 % WER in Spanish: to be tested, not believed |
| ElevenLabs Scribe | about $0.40 an hour | WER 2.0 to 2.6 % in their own benchmarks |

**The cost is not the issue:** a 20-second note is about $0.0015; 100 notes a month for a franchise are about $0.15, against $6 to 20 of the model. **The choice is by quality on Mexican Spanish with OUR words** (document 06 already said: a test with real audios).

## The design

1. **Download and limits** (worker, before the graph): the note is fetched with the existing fetcher; more than 90 seconds or 25 MB gets a specific message («manda audios de hasta minuto y medio»); the audio is deleted after the transcription (document 06).
2. **Transcribe** through a small interface `Transcriber` (one implementation per provider, chosen by a variable; the provider can change without touching the rest). It receives the audio and the **expected terms** (the franchise's recent client names, suppliers and destinations, up to the provider's limit) and returns the text, the language and a confidence (word-level where the provider has it). Each call is logged like a model call (`llm_traces`: node `transcribe_audio`, cost per minute).
3. **Low confidence or empty text:** the bot says what it could not hear («No te escuché bien, ¿me lo repites o lo escribes?»), and never sends doubtful text to the router (document 06). The threshold is calibrated with the test below, not guessed.
4. **The text enters the graph as `source: audio`** with the burst, like any message. A request that WRITES is confirmed as always, and the summary repeats names, amounts and dates (document 06). **A query has no confirmation**, so a wrong transcription gives a wrong answer: for audio, the first line of the reply repeats what was understood (`Entendí: «cuánto debe Norma»`), which costs a line and lets the person correct. *(Decision for Edgar, below.)*
5. **No new request and no new node in the graph.** Only the entrance changes; the transcript is stored in the inbox as text like any message (the audio is not).
6. **Failure modes, each with its own message:** the file cannot be downloaded or converted, the provider fails or times out (the person is asked to type it), a note with no speech, a language that is not Spanish.

## What is measured before building (a few cents, plus the time of Edgar and Gisela)

A set of **20 real voice notes** in Mexican Spanish, recorded by the people who will use it, with what they really say: client names (first name only, surname, both), destinations, amounts («quince mil quinientos», «veinticuatro mil»), dates («el tres de enero», «mañana»), negations, a correction («no, fueron 4 mil»), noise. Each with its written label. Per candidate: the share where names, amounts and dates come out exactly (the part that moves money), the word error rate as a second figure, the cost per note and the time. The provider that wins on names, amounts and dates with our terms given as hints is the one; a tie goes to the cheaper and the simpler.

## What Edgar decides

1. Record the 20 notes (names and amounts as he really says them), or at least 10 with Gisela.
2. The echo `Entendí: «…»` in the answer to audio: always, only for queries, or never. **Recommendation: always for audio** (it is the only check a query has).
3. Whether the expected terms (the franchise's own client names) may be sent to the provider as hints. They are personal data going to a third party, like the audio itself: **recommendation: yes, and name the provider in each franchise's privacy notice** (the Mexican data protection law of 2025 asks to document transfers to third parties; a lawyer reviews it before selling).

## Not in this design

Answering with a voice note, phone calls, several speakers, languages other than Spanish, keeping the audio.

## Order of work, when approved

1. The test set and the comparison of two or three providers (needs the recordings).
2. `transcribe_audio` with the `Transcriber` interface, the format conversion if the winner needs it, the cost in `llm_traces`.
3. The entrance in the worker before the graph, the echo and the low-confidence reply; tests with recorded fixtures; scenarios with the real provider.
4. The documents (05, 06, 33) updated, and the spend of each step said before it is run.

## Built (2026-10-07)

`staff_bot_v2/voice.py`; the webhook stores a voice note as it came (`source = 'audio'`, the media in `attachment`, no refusal any more); `runner.run_turn` turns the voice notes of a burst into text BEFORE the graph (`voice.prepare`) and says first «Entendí: «…»» for each one that was heard, or the reason it was not. `GeminiTranscriber` (Gemini 2.5 Flash, no thinking, the key in a header) is the first provider behind the `Transcriber` interface; the audio is downloaded, transcribed and dropped; the transcript becomes the text of the inbox row; every call is logged in `llm_traces` (`transcribe_audio`) after the franchise's budget is checked. **Voice is on only when `GEMINI_API_KEY` is set in the worker**; without it a voice note is answered «Todavía no entiendo audios» as before.

Failures, each with its own message: no speech, a part marked `[inaudible]` (the person is asked to repeat), a note above 300 KB (about two minutes), a provider error or timeout, a download that fails, a spent budget. A burst of text and a failed note goes on with the text.

**Tested without the real provider:** 14 tests (`tests/test_voice.py`) with a fake transcriber and a fake HTTP answer, the webhook test and the full suite (2922). **Tested with the real provider before this build:** the nine notes (`evals/voice/compare_providers.py`: every name, amount and date right). **NOT tested with the real provider after the build:** the free tier's quota ran out (HTTP 429), so `voice.py` itself, the `[inaudible]` marker and the silence answer have not heard a real audio yet: that needs the paid key.

**To switch it on:** a Gemini API key with billing on, set only in the WORKER (`railway variables --service staff-bot-worker --set GEMINI_API_KEY=...`, typed by Edgar: the key is not pasted in the chat), after checking that the paid tier's data terms do not use the audio to improve Google's products and naming the provider in each franchise's privacy notice.

## First measurement (2026-10-07): Gemini 2.5 Flash, 9 recordings of Edgar

`evals/voice/compare_providers.py` (the audios stay local, `.gitignore`). The nine notes: the sentences with a name and a date, an amount, dollars, a correction, a dictated phone number, and two in a noisy place. **Without hints: names 10/10, amounts 7/7, dates 4/4: every note came out as said.** (Two labels were wrong, not the transcription: Edgar said «sesenta y cuatro mil» where the sentence said «setenta», and «Hoteldo» where it said «Viajes Aurora»; fixed in `frases.json`.) That includes the correction («no, fueron 4000, no 5000»), the two currencies, a dictated phone number and the two noisy notes; a note takes about 2.5 seconds.

**What the Gemini pages say** (opened 2026-10-07): [audio understanding](https://ai.google.dev/gemini-api/docs/audio): 32 tokens per second of audio, `audio/ogg` and `audio/opus` accepted directly (no conversion, no FFmpeg), up to 9.5 hours a request, **no confidence score and no word timestamps are documented**. [Pricing](https://ai.google.dev/gemini-api/docs/pricing): Gemini 2.5 Flash, paid, audio input $1.00 and output $2.50 per million tokens, which is **about $0.002 a minute of audio plus the transcript** (a 20-second note, under $0.001; less than half of GPT Transcribe's $0.0045). The free tier limits the requests a minute and a day (our runs hit HTTP 429) and, as Google's terms say for free services, may use the content to improve its products: **production needs the paid tier, and the paid tier's data terms must be checked and named in each franchise's privacy notice** (the page summary read here did not make that row clear).

**What this changes in the design:** (1) the «low confidence» gate of document 06 cannot use a score from this provider; it is replaced by what the design already has: the confirmation summary for writes and the echo `Entendí: «…»` for queries, plus asking the model that transcribes to mark, in the same call, a part it did not hear well (to be tested). (2) No audio conversion is needed.

**Not compared:** the key of OpenAI in `.env` is rejected (HTTP 401), so GPT Transcribe is untested, and Deepgram needs an account. Nine recordings of one voice, all right, only say that this provider is good enough on a first, easy test; they do not say it is the best. The interface `Transcriber` keeps the choice reversible.

## The first real start (2026-10-07): the model changed, and what the names need

Two things the real key showed, that the fake provider could not. (1) **The key of a new Google project cannot use `gemini-2.5-flash`** («no longer available to new users», HTTP 404): the worker was ON with a model that answered 404, so a voice note would have got «No pude escuchar ese audio». The default is now **`gemini-3.1-flash-lite`**, the cheapest current one (audio $0.50 per million tokens, about $0.001 a minute; 2.5 s a note). (2) Measured on the nine notes with that key: `gemini-3.1-flash-lite` names 8/10, `gemini-3.8-flash` names 8/10 (5 times the price and 7 s), both amounts 7/7 and dates 4/4; the cheap model without hints varied between runs (7/10 and 8/10) and **with the names of the franchise as hints it got 10/10 with the word error rate falling from 38 % to 10 %**. This reverses the earlier recommendation of not sending names: with this model the hints DO help. Whether to send them is Edgar's decision (they are personal data going to a third party, like the audio); if yes, only the franchise's own client, supplier and destination names, a bounded number of the most recent. Latency has spikes (28 s and 46 s in two runs): the timeout is 60 s with one retry, inside the lease of the burst.

## The vocabulary of the franchise (2026-10-08): `gemini-3.5-transcribe`

Edgar's first real voice notes (2026-10-08, 01:00 UTC) worked end to end and failed in one place: the name «Valerie Bala» came out «Vala» and «Valla», three times, and the bot could not find the sale. **The practice** (opened 2026-10-08): contextual biasing, a lean list of likely terms handed to the recogniser ([Soniox on context biasing](https://soniox.com/wiki/context-biasing): the fifty product names of your calls, not the catalog; an over-boosted list makes it hear the names where they are not) and, as a second layer, resolving the entities after the recognition ([entity resolution for noisy ASR transcripts](https://preview.aclanthology.org/menus/D19-3011/)). **Done:** the dedicated model `gemini-3.5-transcribe` ([its page](https://ai.google.dev/gemini-api/docs/transcribe): the Interactions endpoint, `custom_vocabulary` up to 1,000 terms and best results with up to 100, `es-419`, OGG/Opus accepted) and `voice.expected_terms`: at every note, from the franchise's OWN database, its most recently touched clients, its suppliers and its destinations, at most 100, without repeats, nothing of another franchise and nothing deleted. **Nothing is set up per franchise.**

**Measured on the nine notes, production class, with a list of 36 terms that includes names that are not in the audios: names 10/10, amounts 7/7, dates 4/4; a note about 1.6 s; the nine notes cost $0.0055 in all** (about $0.0006 a note; a minute of audio is about $0.005, from the pricing page). Without the list the same model got the names 8/10 (the «Vala» of the real chat). A silent file gives an empty text, answered «No escuché nada». Rate limit at the first billing tier: 10 requests a minute (the code waits and asks again once).

**Limits, declared:** (1) this model takes no prompt, so the `[inaudible]` marker no longer exists; a doubtful part is caught only by the echo `Entendí: «…»` and, for a write, by the summary. (2) In verbatim mode it writes «$64,000» where the person said «sesenta y cuatro mil dólares»: the currency word is lost, so the bot asks the currency (a safe failure, and the echo shows it). (3) It writes amounts as «48 000» sometimes: the readers already take amounts by value. (4) The second layer (a phonetic tolerance in the search of a sale) is not built: it is for when a franchise has enough clients for the list to be cut.
