# -*- coding: utf-8 -*-
"""Signs the Firefox build of the extension on addons.mozilla.org (channel «unlisted»: self-distributed, never in the store) and publishes it for self-hosted updates.

    python browser_assistant/sign_firefox.py

What it does: builds `dist/voyage-assistant-firefox.zip` (build.py), uploads it as the version in `manifest.firefox.json`, waits until Mozilla has signed it, downloads the signed .xpi to
`browser_assistant/signed/voyage-assistant-<version>.xpi` and rewrites `signed/updates.json`, the update manifest that every installed copy asks (the manifest's `update_url`, served by
`staff_bot_v2/extension_updates.py`). Commit the two files and deploy `staff-bot-web`: Firefox then updates the installed extension by itself (it checks about once a day).

Credentials: an API key and secret created on https://addons.mozilla.org/en-US/developers/addon/api/key/ , in the environment or in the project's `.env` as `AMO_JWT_ISSUER` (the key,
«user:...») and `AMO_JWT_SECRET`. They are never printed. Mozilla signs each version number once: raise `version` in both manifests before signing again.

Read from Mozilla's documentation (the 2022 snapshot of addons-server): JWT HS256 with the claims iss / jti / iat / exp (exp at most five minutes after iat) in `Authorization: JWT <token>`;
`PUT /api/v5/addons/<id>/versions/<version>/` with the multipart fields `upload` and `channel`; the same address answers the status (`processed`, `valid`, `files[].signed`,
`files[].download_url`, `files[].hash`); `GET /api/v5/file/<id>/<name>` downloads the signed file (a 302 to a mirror carries `X-Target-Digest`).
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
SIGNED = ROOT / "signed"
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


def sign(issuer: str, secret: str) -> pathlib.Path:
    import build   # the sibling script that zips the two browsers' builds

    manifest = json.loads((ROOT / "manifest.firefox.json").read_text(encoding="utf-8"))
    guid, version = manifest["browser_specific_settings"]["gecko"]["id"], manifest["version"]
    SIGNED.mkdir(exist_ok=True)
    target = SIGNED / f"voyage-assistant-{version}.xpi"
    if target.exists():
        print(f"La versión {version} ya está firmada: {target}")
        return target
    package = build.build("firefox", "manifest.firefox.json")
    url = f"{API}/addons/{urllib.parse.quote(guid, safe='@')}/versions/{version}/"
    body, content_type = multipart({"channel": "unlisted"}, "upload", package.name, package.read_bytes())
    status, _, data = call("PUT", url, make_jwt(issuer, secret), body, content_type)
    if status == 409:
        sys.exit(f"Mozilla ya tiene la versión {version}: sube el número de versión en los dos manifiestos y vuelve a intentarlo.")
    if status not in (200, 201, 202):
        sys.exit(f"Mozilla contestó {status} al subir la versión: {data[:400]!r}")
    print(f"Versión {version} subida; esperando la firma de Mozilla…")
    deadline = time.time() + POLL_LIMIT_SECONDS
    while True:
        status, _, data = call("GET", url, make_jwt(issuer, secret))
        info = json.loads(data) if status == 200 else {}
        files = info.get("files") or []
        if files and files[0].get("signed"):
            break
        if info.get("processed") and info.get("valid") is False:
            sys.exit(f"Mozilla rechazó la versión; el detalle está en {info.get('validation_url')}")
        if time.time() > deadline:
            sys.exit("Mozilla no terminó de firmar en 10 minutos: vuelve a correr el script más tarde (la versión ya está subida).")
        time.sleep(POLL_SECONDS)
    entry = files[0]
    status, headers, data = call("GET", entry["download_url"], make_jwt(issuer, secret))
    expected = entry.get("hash") or ""
    if status in (301, 302, 303, 307, 308):   # a mirror: it is fetched without the token
        expected = headers.get("X-Target-Digest") and "sha256:" + headers["X-Target-Digest"] or expected
        status, _, data = call("GET", headers["Location"])
    if status != 200:
        sys.exit(f"No pude bajar el archivo firmado (HTTP {status}).")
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
    print("Actualizado signed/updates.json. Falta: subir los dos archivos de signed/ a master y desplegar staff-bot-web; Firefox se actualiza solo en unas horas.")


if __name__ == "__main__":
    main()
