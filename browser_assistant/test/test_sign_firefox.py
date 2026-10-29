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
