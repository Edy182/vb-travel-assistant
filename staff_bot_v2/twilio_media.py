# -*- coding: utf-8 -*-
"""Downloads a file a person sent over WhatsApp (Twilio serves it from a URL; it doesn't send the bytes).

The `fetch(attachment)` function the runner needs (`runner.Fetch`). Kept apart from the runner so the runner
doesn't know how Twilio serves media, and apart from the webhook so that answering Twilio stays instant.

What it guards, because the URL comes from a webhook body:
- The webhook's signature was checked before anything got here, so the URL is Twilio's own. Even so: https only, and
  only Twilio's hosts (and the CDN they redirect to); a redirect to anything else is refused.
- The account credentials go ONLY to Twilio's own hosts, never to wherever a redirect points.
- At most `MAX_FILE_BYTES + 1` bytes are read, so a giant file can't fill memory (`validate_file` then refuses it).
- Timeouts on connecting and reading.

`[NEEDS CLARIFICATION]` which CDN hosts Twilio redirects media to isn't in its documentation as read on
2026-09-29 (`ALLOWED_HOST_SUFFIXES` is the assumption); a real download on the first deploy settles it, and a
refused redirect says which host it was.
"""
from __future__ import annotations

from urllib.parse import urlsplit

from staff_bot_v2.documents import MAX_FILE_BYTES

MAX_REDIRECTS = 3
TIMEOUT_SECONDS = (5, 20)  # connect, read
CREDENTIAL_HOSTS = ("api.twilio.com", "media.twiliocdn.com")
ALLOWED_HOST_SUFFIXES = (".twilio.com", ".twiliocdn.com", ".amazonaws.com")


class MediaDownloadError(RuntimeError):
    """The file couldn't be downloaded; the message says why and never includes a credential."""


def _check(url: str) -> str:
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    if parts.scheme != "https":
        raise MediaDownloadError(f"refused: not https ({parts.scheme or 'no scheme'})")
    if parts.username or parts.password:
        raise MediaDownloadError("refused: the address carries credentials")
    if not any(host == suffix[1:] or host.endswith(suffix) for suffix in ALLOWED_HOST_SUFFIXES):
        raise MediaDownloadError(f"refused: host {host!r} is not one of Twilio's")
    return host


class TwilioMediaFetcher:
    """`fetcher(attachment) -> bytes`. `session` is a `requests.Session` (injected in tests)."""

    def __init__(self, account_sid: str, auth_token: str, session=None):
        import requests
        self._auth = (account_sid, auth_token)
        self._session = session or requests.Session()

    def __call__(self, attachment: dict) -> bytes:
        url = attachment.get("url") or ""
        for _ in range(MAX_REDIRECTS + 1):
            host = _check(url)
            response = self._session.get(
                url, auth=self._auth if host in CREDENTIAL_HOSTS else None, allow_redirects=False,
                stream=True, timeout=TIMEOUT_SECONDS)
            try:
                if response.status_code in (301, 302, 303, 307, 308):
                    url = response.headers.get("Location") or ""
                    continue
                if response.status_code != 200:
                    raise MediaDownloadError(f"Twilio answered {response.status_code} for the file")
                content = b""
                for chunk in response.iter_content(chunk_size=64 * 1024):
                    content += chunk
                    if len(content) > MAX_FILE_BYTES:
                        return content[: MAX_FILE_BYTES + 1]  # enough for `validate_file` to say "too large"
                return content
            finally:
                response.close()
        raise MediaDownloadError(f"more than {MAX_REDIRECTS} redirects")
