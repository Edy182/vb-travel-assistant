# -*- coding: utf-8 -*-
"""Compares speech-to-text providers on the recorded voice notes (document 41). It costs cents.

    python evals/voice/compare_providers.py --provider gemini --model gemini-2.5-flash
    python evals/voice/compare_providers.py --provider gemini --model gemini-2.5-flash --hints     # gives the franchise's names as context

The audios are in `evals/voice/audios/<id>.ogg` (WhatsApp voice notes, Opus), the sentences and what must come out exactly in `frases.json`. The audios are NOT committed (they are a person's
voice): `.gitignore` leaves them out. For each file it prints the transcript and whether the NAMES, the AMOUNTS and the DATES came out right (the part that moves money), then the word error
rate against the sentence that was read (a second figure: the reader says the sentence in their own way, so it is a guide, not a score).

Reads the key of the provider (GOOGLE_API_KEY, OPENAI_API_KEY) from the environment or `.env`; it never prints it.
"""
import argparse
import base64
import json
import os
import re
import sys
import time
import unicodedata

import requests
from dotenv import load_dotenv

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))

HINT_TERMS = ["Valerie Bala Duarte", "Norma Beltrán Ríos", "Luis Duarte", "Marisol Ruiz", "Javier Duarte Carmona", "Javier Zaragoza Burgos", "Fernando Zapata Burgos", "Ana Duarte",
              "Julián Rivas Carmona", "Mayoreo Sol", "Viajes Aurora", "Sofía Pérez", "Los Cabos", "Punta Cana", "Cancún", "Japón", "Oaxaca", "Mérida", "Zaragoza"]

INSTRUCTION = ("Transcribe literalmente en español de México esta nota de voz de una agente de viajes a su asistente. Escribe exactamente lo que dice, sin resumir, sin corregir y sin agregar nada. "
               "Escribe los montos y las fechas como se dicen. Responde SOLO con la transcripción.")


def transcribe_gemini(model: str, path: str, hints: bool) -> tuple[str, dict]:
    key = os.environ["GOOGLE_API_KEY"]
    with open(path, "rb") as handle:
        data = base64.b64encode(handle.read()).decode("ascii")
    text = INSTRUCTION + (" Nombres que pueden aparecer: " + ", ".join(HINT_TERMS) + "." if hints else "")
    body = {"contents": [{"parts": [{"text": text}, {"inline_data": {"mime_type": "audio/ogg", "data": data}}]}], "generationConfig": {"temperature": 0}}
    for _ in range(4):   # the free tier limits the requests a minute: wait and ask again
        response = requests.post(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent", params={"key": key}, json=body, timeout=120)
        if response.status_code != 429:
            break
        time.sleep(30)
    if response.status_code != 200:
        return f"[ERROR {response.status_code}] {response.text[:200]}", {}
    payload = response.json()
    try:
        out = "".join(part.get("text", "") for part in payload["candidates"][0]["content"]["parts"]).strip()
    except (KeyError, IndexError):
        out = f"[NO TEXT] {json.dumps(payload)[:200]}"
    return out, payload.get("usageMetadata", {})


def transcribe_openai(model: str, path: str, hints: bool) -> tuple[str, dict]:
    key = os.environ["OPENAI_API_KEY"]
    with open(path, "rb") as handle:
        files = {"file": (os.path.basename(path), handle.read(), "audio/ogg")}
    data = {"model": model, "language": "es"}
    if hints:
        data["prompt"] = "Nombres que pueden aparecer: " + ", ".join(HINT_TERMS) + "."
    response = requests.post("https://api.openai.com/v1/audio/transcriptions", headers={"Authorization": f"Bearer {key}"}, files=files, data=data, timeout=120)
    if response.status_code != 200:
        return f"[ERROR {response.status_code}] {response.text[:200]}", {}
    return response.json().get("text", "").strip(), {}


PROVIDERS = {"gemini": transcribe_gemini, "openai": transcribe_openai}

# ---- scoring ----

ONES = {"cero": 0, "un": 1, "uno": 1, "una": 1, "dos": 2, "tres": 3, "cuatro": 4, "cinco": 5, "seis": 6, "siete": 7, "ocho": 8, "nueve": 9, "diez": 10, "once": 11, "doce": 12, "trece": 13,
        "catorce": 14, "quince": 15, "dieciseis": 16, "diecisiete": 17, "dieciocho": 18, "diecinueve": 19, "veinte": 20, "veintiun": 21, "veintiuno": 21, "veintidos": 22, "veintitres": 23,
        "veinticuatro": 24, "veinticinco": 25, "veintiseis": 26, "veintisiete": 27, "veintiocho": 28, "veintinueve": 29}
TENS = {"treinta": 30, "cuarenta": 40, "cincuenta": 50, "sesenta": 60, "setenta": 70, "ochenta": 80, "noventa": 90}
HUNDREDS = {"cien": 100, "ciento": 100, "doscientos": 200, "trescientos": 300, "cuatrocientos": 400, "quinientos": 500, "seiscientos": 600, "setecientos": 700, "ochocientos": 800, "novecientos": 900}


def plain(text: str) -> str:
    folded = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode("ascii").lower()
    return " ".join(re.sub(r"[^a-z0-9$,.:%]+", " ", folded).split())


def words_to_digits(text: str) -> str:
    """«quince mil quinientos» -> «15500», «veinte» -> «20»: so a number said in words and a number written in digits are compared by value."""
    tokens = [t if t[:1].isdigit() else t.strip(".,:;$%") for t in plain(text).split()]
    tokens, out, i = [t for t in tokens if t], [], 0

    def number_at(start):
        total, current, used, seen = 0, 0, 0, False
        j = start
        while j < len(tokens):
            word = tokens[j]
            if word == "y" and seen and j + 1 < len(tokens) and (tokens[j + 1] in ONES or tokens[j + 1] in TENS):
                j += 1
                continue
            if word in HUNDREDS:
                current += HUNDREDS[word]
            elif word in TENS:
                current += TENS[word]
            elif word in ONES:
                current += ONES[word]
            elif word == "mil":
                total += (current or 1) * 1000
                current = 0
            else:
                break
            seen = True
            j += 1
            used = j - start
        return (total + current, used) if seen else (None, 0)

    while i < len(tokens):
        value, used = number_at(i)
        if value is not None and used:
            out.append(str(value))
            i += used
        else:
            out.append(tokens[i])
            i += 1
    return " ".join(out)


def numbers_of(text: str) -> set[str]:
    converted = words_to_digits(text)
    found = set()
    for token in re.findall(r"\d[\d.,]*", converted):
        token = token.rstrip(".,")
        if re.fullmatch(r"\d{1,3}([,.]\d{3})+", token):
            token = re.sub(r"[,.]", "", token)
        found.add(token.replace(",", "").split(".")[0] if re.fullmatch(r"\d+[.,]0+", token) else token)
    return found


MONTHS = {"ene": ("enero", "ene", "1"), "feb": ("febrero", "feb", "2"), "dic": ("diciembre", "dic", "12"), "septiembre": ("septiembre", "sep", "9")}


def name_ok(expected: str, transcript: str) -> bool:
    heard = set(re.findall(r"[a-z0-9]+", plain(transcript)))     # no punctuation: «Sol.» is «sol»
    return all(part in heard for part in re.findall(r"[a-z0-9]+", plain(expected)))


def date_ok(expected: str, transcript: str) -> bool:
    parts = expected.split()
    if len(parts) == 2 and parts[1] in MONTHS:
        converted = words_to_digits(transcript)
        return parts[0] in re.findall(r"\d+", converted) and any(m in converted.split() or m in plain(transcript) for m in MONTHS[parts[1]][:2])
    return plain(expected) in plain(transcript)


def wer(reference: str, hypothesis: str) -> float:
    ref, hyp = words_to_digits(reference).split(), words_to_digits(hypothesis).split()
    if not ref:
        return 0.0
    previous = list(range(len(hyp) + 1))
    for i, r in enumerate(ref, 1):
        current = [i]
        for j, h in enumerate(hyp, 1):
            current.append(min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + (r != h)))
        previous = current
    return previous[-1] / len(ref)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--provider", choices=sorted(PROVIDERS), required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--hints", action="store_true", help="give the names of the franchise as context to the recogniser")
    parser.add_argument("--only", default=None, help="ids of the sentences to run, separated by commas (default: every sentence that has an audio)")
    args = parser.parse_args()
    load_dotenv(os.path.join(ROOT, ".env"))
    sentences = json.load(open(os.path.join(HERE, "frases.json"), encoding="utf-8"))["sentences"]
    totals = {"names": [0, 0], "amounts": [0, 0], "dates": [0, 0]}
    wers, seconds = [], []
    print(f"provider={args.provider} model={args.model} hints={args.hints}")
    for item in sentences:
        path = os.path.join(HERE, "audios", f"{item['id']}.ogg")
        if not os.path.exists(path) or (args.only and item["id"] not in args.only.split(",")):
            continue
        started = time.perf_counter()
        text, usage = PROVIDERS[args.provider](args.model, path, args.hints)
        seconds.append(time.perf_counter() - started)
        have = numbers_of(text)
        marks = {"names": [name_ok(n, text) for n in item["names"]], "amounts": [a in have for a in item["amounts"]], "dates": [date_ok(d, text) for d in item["dates"]]}
        for key, results in marks.items():
            totals[key][0] += sum(results)
            totals[key][1] += len(results)
        error = wer(item["say"], text)
        wers.append(error)
        flags = " ".join(f"{k}:{sum(v)}/{len(v)}" for k, v in marks.items() if v)
        print(f"\n[{item['id']}] {flags}  WER {error:.0%}  ({seconds[-1]:.1f}s)\n  said : {item['say']}\n  heard: {text}")
    print("\nTOTAL (exact):", {k: f"{v[0]}/{v[1]}" for k, v in totals.items()}, "| mean WER", f"{sum(wers) / max(len(wers), 1):.0%}", "| median time", f"{sorted(seconds)[len(seconds) // 2]:.1f}s" if seconds else "")
    return 0


if __name__ == "__main__":
    sys.exit(main())
