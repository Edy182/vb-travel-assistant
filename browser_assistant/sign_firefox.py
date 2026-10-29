# -*- coding: utf-8 -*-
"""Signs the Firefox build of the extension on addons.mozilla.org (channel «unlisted»: self-distributed, never in the store) and publishes it for self-hosted updates.

    python browser_assistant/sign_firefox.py

What it does: builds `dist/voyage-assistant-firefox.zip` (build.py), uploads it as the version in `manifest.firefox.json`, waits until Mozilla has signed it, downloads the signed .xpi to
`staff_bot_v2/extension_signed/voyage-assistant-<version>.xpi` and rewrites `extension_signed/updates.json`, the update manifest that every installed copy asks (the manifest's `update_url`, served by
`staff_bot_v2/extension_updates.py`). Commit the two files (they are in `staff_bot_v2/extension_signed/`) and deploy `staff-bot-web`: Firefox then updates the installed extension by itself (it checks about once a day).

Credentials: an API key and secret created on https://addons.mozilla.org/en-US/developers/addon/api/key/ , in the environment or in the project's `.env` as `AMO_JWT_ISSUER` (the key,
«user:...») and `AMO_JWT_SECRET`. They are never printed. Mozilla signs each version number once: raise `version` in both manifests before signing again.

Mozilla's CURRENT flow, read from the code of its own client (web-ext, src/util/submit-addon.js and src/cmd/sign.js): `POST /api/v5/addons/upload/` (multipart `upload` + `channel`), poll
`GET /api/v5/addons/upload/<uuid>/` until `processed` (and `valid`), `PUT /api/v5/addons/addon/<id>/` with the JSON `{"version": {"upload": "<uuid>"}}` (creates the version of the add-on whose
id is in the manifest), poll `GET /api/v5/addons/addon/<id>/versions/<version id>/` until `file.status == "public"` and download `file.url`. JWT HS256 with `iss`, `iat`, `exp` (and `jti`) in
`Authorization: JWT <token>`. The 2022 documentation's `PUT /api/v5/addons/<id>/versions/<version>/` answers 404 today (found the first time this script ran against Mozilla).
"""
import base64
import hashlib
import hmac
import json
import os
import pathlib
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

ROOT = pathlib.Path(__file__).resolve().parent
SIGNED = ROOT.parent / "staff_bot_v2" / "extension_signed"   # under staff_bot_v2/: a path Railway watches, so a new signature always triggers a deploy of the web service
API = "https://addons.mozilla.org/api/v5"
UPDATE_BASE = "https://staff-bot-web-production.up.railway.app/extension"
POLL_SECONDS = 6
POLL_LIMIT_SECONDS = 600
VERSION_FILE = re.compile(r"voyage-assistant-(\d+)\.(\d+)\.(\d+)\.xpi")


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def make_jwt(issuer: str, secret: str, now: float | None = None) -> str:
    """A token for ONE request: the four claims Mozilla asks for, HS256, valid for a minute."""
    issued = int(time.time() if now is None else now)
    header = {"alg": "HS256", "typ": "JWT"}
    claims = {"iss": issuer, "jti": uuid.uuid4().hex, "iat": issued, "exp": issued + 60}
    signing_input = _b64url(json.dumps(header, separators=(",", ":")).encode()) + "." + _b64url(json.dumps(claims, separators=(",", ":")).encode())
    return signing_input + "." + _b64url(hmac.new(secret.encode(), signing_input.encode(), hashlib.sha256).digest())


def multipart(fields: dict, file_field: str, file_name: str, content: bytes) -> tuple[bytes, str]:
    boundary = uuid.uuid4().hex
    parts = [f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode() for name, value in fields.items()]
    parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{file_field}"; filename="{file_name}"\r\nContent-Type: application/octet-stream\r\n\r\n'.encode() + content + b"\r\n")
    parts.append(f"--{boundary}--\r\n".encode())
    return b"".join(parts), f"multipart/form-data; boundary={boundary}"


def credentials(env=None, env_file: pathlib.Path | None = None) -> tuple[str, str]:
    env = os.environ if env is None else env
    env_file = ROOT.parent / ".env" if env_file is None else env_file
    values = {name: env.get(name, "") for name in ("AMO_JWT_ISSUER", "AMO_JWT_SECRET")}
    if env_file.exists():
        for line in env_file.read_text(encoding="utf-8", errors="replace").splitlines():
            found = re.match(r"\s*(AMO_JWT_ISSUER|AMO_JWT_SECRET)\s*=\s*(.*?)\s*$", line)
            if found and not values[found.group(1)]:
                values[found.group(1)] = found.group(2).strip("'\"")
    return values["AMO_JWT_ISSUER"], values["AMO_JWT_SECRET"]


def version_key(name: str) -> tuple[int, int, int]:
    found = VERSION_FILE.fullmatch(name)
    return tuple(int(x) for x in found.groups()) if found else (0, 0, 0)


def build_updates(signed_dir: pathlib.Path, gecko_id: str, base_url: str = UPDATE_BASE) -> dict:
    """The update manifest Firefox reads (Extension Workshop, «Updating your extension»): every signed version with its https link and the sha256 of the file."""
    updates = []
    for path in sorted((p for p in signed_dir.glob("voyage-assistant-*.xpi") if VERSION_FILE.fullmatch(p.name)), key=lambda p: version_key(p.name)):
        version = ".".join(str(x) for x in version_key(path.name))
        updates.append({"version": version, "update_link": f"{base_url}/{path.name}", "update_hash": "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()})
    return {"addons": {gecko_id: {"updates": updates}}}


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def call(method: str, url: str, token: str | None = None, body: bytes | None = None, content_type: str | None = None) -> tuple[int, dict, bytes]:
    request = urllib.request.Request(url, data=body, method=method)
    if token:
        request.add_header("Authorization", "JWT " + token)
    if content_type:
        request.add_header("Content-Type", content_type)
    opener = urllib.request.build_opener(_NoRedirect)
    try:
        with opener.open(request, timeout=120) as response:
            return response.status, dict(response.headers), response.read()
    except urllib.error.HTTPError as error:
        return error.code, dict(error.headers), error.read()


def _json(status: int, data: bytes, what: str) -> dict:
    if not 200 <= status < 300:
        sys.exit(f"Mozilla contestó {status} ({what}): {data[:500]!r}")
    return json.loads(data)


def _download(url: str, issuer: str, secret: str) -> tuple[int, dict, bytes]:
    """The signed file, with the token for Mozilla's own address; a redirect to another host (a mirror) is followed without it."""
    status, headers, data = call("GET", url, make_jwt(issuer, secret))
    for _ in range(3):
        if status not in (301, 302, 303, 307, 308):
            break
        target = urllib.parse.urljoin(url, headers.get("Location", ""))
        same_host = urllib.parse.urlsplit(target).hostname == urllib.parse.urlsplit(url).hostname
        status, headers, data = call("GET", target, make_jwt(issuer, secret) if same_host else None)
        url = target
    return status, headers, data


def sign(issuer: str, secret: str, *, sleep=time.sleep, interval: float = POLL_SECONDS) -> pathlib.Path:
    import build   # the sibling script that zips the two browsers' builds

    manifest = json.loads((ROOT / "manifest.firefox.json").read_text(encoding="utf-8"))
    guid, version = manifest["browser_specific_settings"]["gecko"]["id"], manifest["version"]
    SIGNED.mkdir(exist_ok=True)
    target = SIGNED / f"voyage-assistant-{version}.xpi"
    if target.exists():
        print(f"La versión {version} ya está firmada: {target}")
        return target
    package = build.build("firefox", "manifest.firefox.json")

    # 1. the file
    body, content_type = multipart({"channel": "unlisted"}, "upload", package.name, package.read_bytes())
    upload = _json(*call("POST", f"{API}/addons/upload/", make_jwt(issuer, secret), body, content_type)[::2], "subir el archivo")
    uuid_ = upload["uuid"]
    print("Archivo subido; esperando la validación de Mozilla…")
    # 2. its validation
    deadline = time.time() + 300
    while True:
        detail = _json(*call("GET", f"{API}/addons/upload/{uuid_}/", make_jwt(issuer, secret))[::2], "validación")
        if detail.get("processed"):
            break
        if time.time() > deadline:
            sys.exit("Mozilla no terminó de validar en 5 minutos: vuelve a correr el script más tarde.")
        sleep(interval)
    if not detail.get("valid"):
        sys.exit("Mozilla rechazó el archivo: " + json.dumps(detail.get("validation"), ensure_ascii=False, indent=2)[:1500])
    # 3. the version of the add-on whose id is in the manifest
    payload = json.dumps({"version": {"upload": uuid_}}).encode()
    status, _, data = call("PUT", f"{API}/addons/addon/{guid}/", make_jwt(issuer, secret), payload, "application/json")
    if status == 409:
        sys.exit(f"Mozilla ya tiene la versión {version}: sube el número de versión en los dos manifiestos y vuelve a intentarlo.")
    created = _json(status, data, "crear la versión")
    version_id = (created.get("version") or {}).get("id")
    if not version_id:
        sys.exit(f"Mozilla no dijo el id de la versión creada: {json.dumps(created)[:400]}")
    print(f"Versión {version} creada; esperando la firma…")
    # 4. its signature
    deadline = time.time() + POLL_LIMIT_SECONDS
    while True:
        info = _json(*call("GET", f"{API}/addons/addon/{guid}/versions/{version_id}/", make_jwt(issuer, secret))[::2], "estado de la versión")
        entry = info.get("file") or {}
        if entry.get("status") == "public" and entry.get("url"):
            break
        if time.time() > deadline:
            sys.exit("Mozilla no terminó de firmar en 10 minutos: vuelve a correr el script más tarde (la versión ya está creada; si Mozilla la rechaza, sube el número de versión).")
        sleep(interval)
    status, headers, data = _download(entry["url"], issuer, secret)
    if status != 200:
        sys.exit(f"No pude bajar el archivo firmado (HTTP {status}).")
    expected = entry.get("hash") or ""
    if expected.startswith("sha256:") and hashlib.sha256(data).hexdigest() != expected[7:]:
        sys.exit("El archivo bajado no coincide con la huella que da Mozilla: no lo guardo.")
    target.write_bytes(data)
    print(f"Firmada: {target}")
    return target


def main() -> None:
    issuer, secret = credentials()
    if not issuer or not secret:
        sys.exit("Faltan AMO_JWT_ISSUER y AMO_JWT_SECRET (la llave y el secreto de https://addons.mozilla.org/en-US/developers/addon/api/key/): ponlos en el entorno o en el .env del proyecto.")
    manifest = json.loads((ROOT / "manifest.firefox.json").read_text(encoding="utf-8"))
    sign(issuer, secret)
    updates = build_updates(SIGNED, manifest["browser_specific_settings"]["gecko"]["id"])
    (SIGNED / "updates.json").write_text(json.dumps(updates, indent=2) + "\n", encoding="utf-8")
    print("Actualizado extension_signed/updates.json. Falta: subir los dos archivos de staff_bot_v2/extension_signed/ a master y desplegar staff-bot-web; Firefox se actualiza solo en unas horas.")


if __name__ == "__main__":
    main()
