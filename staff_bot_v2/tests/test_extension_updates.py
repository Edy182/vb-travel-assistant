"""The files Firefox asks for to update the extension by itself: only the update manifest and the signed versions are served, and nothing else of the project."""
import json

import pytest

from staff_bot_v2 import extension_updates
from staff_bot_v2.webhook import create_app
from staff_bot_v2.storage import LocalDiskStorage


@pytest.fixture()
def signed(tmp_path, monkeypatch):
    (tmp_path / "updates.json").write_text(json.dumps({"addons": {}}), encoding="utf-8")
    (tmp_path / "voyage-assistant-0.9.2.xpi").write_bytes(b"PK-signed-bytes")
    (tmp_path / "voyage-assistant-0.9.2-chrome.zip").write_bytes(b"PK-chrome-bytes")
    (tmp_path / "secret.txt").write_text("not for the web", encoding="utf-8")
    monkeypatch.setattr(extension_updates, "SIGNED_DIR", tmp_path)
    return tmp_path


def test_only_the_manifest_and_the_signed_versions_are_read(signed):
    assert extension_updates.read("updates.json") == (b'{"addons": {}}', "application/json")
    assert extension_updates.read("voyage-assistant-0.9.2.xpi") == (b"PK-signed-bytes", "application/x-xpinstall")
    assert extension_updates.read("voyage-assistant-0.9.2-chrome.zip") == (b"PK-chrome-bytes", "application/zip")
    assert extension_updates.read("voyage-assistant-0.9.2-chrome.zip/../secret.txt") is None and extension_updates.read("voyage-assistant-0.9.9-chrome.zip") is None and extension_updates.read("voyage-assistant-0.9.2-chrome.zip.txt") is None
    for name in ("secret.txt", "../secret.txt", r"..\secret.txt", "voyage-assistant-0.9.2.xpi/../secret.txt", "voyage-assistant-9.9.9.xpi", "voyage-assistant-0.9.xpi", "UPDATES.JSON", "", "updates.json.bak"):
        assert extension_updates.read(name) is None, name


def test_the_route_serves_them_with_the_right_headers_and_nothing_else(signed, monkeypatch):
    monkeypatch.setenv("DOWNLOAD_LINK_SECRET", "a-test-secret-of-at-least-16-chars")
    client = create_app(get_conn=lambda: None, storage=LocalDiskStorage(str(signed)), auth_token="twilio-test-auth-token", public_base_url="https://bot.example.test").test_client()
    manifest = client.get("/extension/updates.json")
    assert manifest.status_code == 200 and manifest.mimetype == "application/json" and manifest.headers["Cache-Control"] == "no-cache" and manifest.get_json() == {"addons": {}}
    xpi = client.get("/extension/voyage-assistant-0.9.2.xpi")
    assert xpi.status_code == 200 and xpi.mimetype == "application/x-xpinstall" and xpi.data == b"PK-signed-bytes" and "max-age" in xpi.headers["Cache-Control"]
    assert client.get("/extension/secret.txt").status_code == 404 and client.get("/extension/voyage-assistant-1.0.0.xpi").status_code == 404
