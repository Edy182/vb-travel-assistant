"""The pure parts of the signing script: the token Mozilla's API wants, the upload body, where the credentials come from and the update manifest Firefox reads."""
import base64
import hashlib
import hmac
import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import sign_firefox as S  # noqa: E402


def _decode(part: str) -> dict:
    return json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))


def test_the_token_has_the_four_claims_hs256_and_a_valid_signature():
    token = S.make_jwt("user:1:2", "the-secret", now=1_700_000_000)
    header, claims, signature = token.split(".")
    assert _decode(header) == {"alg": "HS256", "typ": "JWT"}
    claims = _decode(claims)
    assert claims["iss"] == "user:1:2" and claims["iat"] == 1_700_000_000 and claims["exp"] - claims["iat"] <= 300 and len(claims["jti"]) >= 16
    expected = hmac.new(b"the-secret", f"{token.split('.')[0]}.{token.split('.')[1]}".encode(), hashlib.sha256).digest()
    assert base64.urlsafe_b64decode(signature + "=" * (-len(signature) % 4)) == expected
    assert S.make_jwt("user:1:2", "the-secret", now=1_700_000_000) != token     # each request has its own jti: a token is never reused


def test_the_upload_body_has_the_channel_and_the_file():
    body, content_type = S.multipart({"channel": "unlisted"}, "upload", "voyage.zip", b"ZIPBYTES")
    boundary = content_type.split("boundary=")[1]
    assert content_type.startswith("multipart/form-data; boundary=") and body.endswith(f"--{boundary}--\r\n".encode())
    assert b'name="channel"\r\n\r\nunlisted\r\n' in body and b'name="upload"; filename="voyage.zip"' in body and b"\r\n\r\nZIPBYTES\r\n" in body


def test_the_credentials_come_from_the_environment_or_the_env_file(tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text("OTHER=1\nAMO_JWT_ISSUER = 'user:9:9'\nAMO_JWT_SECRET=from-file\n", encoding="utf-8")
    assert S.credentials({}, env_file) == ("user:9:9", "from-file")
    assert S.credentials({"AMO_JWT_ISSUER": "user:1:1", "AMO_JWT_SECRET": "from-env"}, env_file) == ("user:1:1", "from-env")      # the environment wins
    assert S.credentials({}, tmp_path / "missing.env") == ("", "")


def test_the_update_manifest_lists_every_signed_version_in_order_with_its_hash(tmp_path):
    (tmp_path / "voyage-assistant-0.10.0.xpi").write_bytes(b"ten")
    (tmp_path / "voyage-assistant-0.9.2.xpi").write_bytes(b"nine")
    (tmp_path / "notes.txt").write_text("not a version", encoding="utf-8")
    updates = S.build_updates(tmp_path, "assistant@usevoyage.pro", "https://example.test/extension")["addons"]["assistant@usevoyage.pro"]["updates"]
    assert [u["version"] for u in updates] == ["0.9.2", "0.10.0"]                     # numeric order, not text order
    assert updates[0] == {"version": "0.9.2", "update_link": "https://example.test/extension/voyage-assistant-0.9.2.xpi", "update_hash": "sha256:" + hashlib.sha256(b"nine").hexdigest()}


# --- the whole flow against a pretend Mozilla (the requests it must make, in order) ---

GUID = "assistant@usevoyage.pro"


class PretendMozilla:
    def __init__(self, signed=b"SIGNED-XPI", put_status=202, valid=True):
        self.calls, self.signed, self.put_status, self.valid, self.polls = [], signed, put_status, valid, {"upload": 0, "version": 0}

    def __call__(self, method, url, token=None, body=None, content_type=None):
        self.calls.append({"method": method, "url": url, "token": bool(token), "body": body, "content_type": content_type})
        api = S.API
        if (method, url) == ("POST", f"{api}/addons/upload/"):
            return 201, {}, json.dumps({"uuid": "u-1"}).encode()
        if (method, url) == ("GET", f"{api}/addons/upload/u-1/"):
            self.polls["upload"] += 1
            done = self.polls["upload"] > 1
            return 200, {}, json.dumps({"processed": done, "valid": done and self.valid, "validation": {"errors": 1}}).encode()
        if (method, url) == ("PUT", f"{api}/addons/addon/{GUID}/"):
            return self.put_status, {}, json.dumps({"version": {"id": 77}}).encode()
        if (method, url) == ("GET", f"{api}/addons/addon/{GUID}/versions/77/"):
            self.polls["version"] += 1
            if self.polls["version"] < 2:
                return 200, {}, json.dumps({"file": {"status": "unreviewed"}}).encode()
            return 200, {}, json.dumps({"file": {"status": "public", "url": "https://addons.mozilla.org/file/77/voyage.xpi", "hash": "sha256:" + hashlib.sha256(self.signed).hexdigest()}}).encode()
        if (method, url) == ("GET", "https://addons.mozilla.org/file/77/voyage.xpi"):
            return 302, {"Location": "https://mirror.example.test/voyage.xpi"}, b""
        if (method, url) == ("GET", "https://mirror.example.test/voyage.xpi"):
            return 200, {}, self.signed
        raise AssertionError(f"unexpected request {method} {url}")


def test_the_flow_uploads_validates_creates_the_version_waits_for_the_signature_and_saves_the_file(tmp_path, monkeypatch):
    mozilla = PretendMozilla()
    monkeypatch.setattr(S, "call", mozilla)
    monkeypatch.setattr(S, "SIGNED", tmp_path)
    saved = S.sign("user:1:2", "secret", sleep=lambda _s: None, interval=0)
    manifest = json.loads((pathlib.Path(S.ROOT) / "manifest.firefox.json").read_text(encoding="utf-8"))
    assert saved == tmp_path / f"voyage-assistant-{manifest['version']}.xpi" and saved.read_bytes() == b"SIGNED-XPI"
    order = [(c["method"], c["url"].replace(S.API, "")) for c in mozilla.calls]
    assert order[0] == ("POST", "/addons/upload/") and order[-2:] == [("GET", "https://addons.mozilla.org/file/77/voyage.xpi"), ("GET", "https://mirror.example.test/voyage.xpi")]
    assert ("PUT", f"/addons/addon/{GUID}/") in order and order.index(("PUT", f"/addons/addon/{GUID}/")) > order.index(("GET", "/addons/upload/u-1/"))   # the version is created after the upload is valid
    upload = mozilla.calls[0]
    assert b'name="channel"\r\n\r\nunlisted' in upload["body"] and b'name="upload"; filename=' in upload["body"] and upload["content_type"].startswith("multipart/form-data")
    put = next(c for c in mozilla.calls if c["method"] == "PUT")
    assert json.loads(put["body"]) == {"version": {"upload": "u-1"}} and put["content_type"] == "application/json"
    assert all(c["token"] for c in mozilla.calls if "mirror.example.test" not in c["url"])        # every request to Mozilla carries its own token
    assert not next(c for c in mozilla.calls if "mirror.example.test" in c["url"])["token"]          # the mirror gets none


def test_a_version_that_already_exists_and_a_file_that_does_not_validate_stop_with_a_clear_message(tmp_path, monkeypatch):
    import pytest
    monkeypatch.setattr(S, "SIGNED", tmp_path)
    monkeypatch.setattr(S, "call", PretendMozilla(put_status=409))
    with pytest.raises(SystemExit) as already:
        S.sign("user:1:2", "secret", sleep=lambda _s: None, interval=0)
    assert "ya tiene la versión" in str(already.value)
    monkeypatch.setattr(S, "call", PretendMozilla(valid=False))
    with pytest.raises(SystemExit) as invalid:
        S.sign("user:1:2", "secret", sleep=lambda _s: None, interval=0)
    assert "rechazó el archivo" in str(invalid.value) and not list(tmp_path.glob("*.xpi"))


def test_a_file_whose_hash_does_not_match_is_not_saved(tmp_path, monkeypatch):
    import pytest
    mozilla = PretendMozilla()
    original = mozilla.__call__
    monkeypatch.setattr(S, "SIGNED", tmp_path)
    fake = PretendMozilla()
    fake.signed = b"SIGNED-XPI"

    def tampered(method, url, token=None, body=None, content_type=None):
        status, headers, data = fake(method, url, token, body, content_type)
        return (status, headers, b"TAMPERED") if url == "https://mirror.example.test/voyage.xpi" else (status, headers, data)

    monkeypatch.setattr(S, "call", tampered)
    with pytest.raises(SystemExit) as error:
        S.sign("user:1:2", "secret", sleep=lambda _s: None, interval=0)
    assert "no coincide con la huella" in str(error.value) and not list(tmp_path.glob("*.xpi"))
