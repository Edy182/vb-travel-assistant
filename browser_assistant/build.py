# -*- coding: utf-8 -*-
"""Packages the extension for each browser into browser_assistant/dist/.

Chrome: the repository folder itself loads unpacked (its manifest.json is Chrome's); `dist/voyage-assistant-chrome.zip` is the same files zipped.
Firefox: `dist/voyage-assistant-firefox.zip` has the same files with `manifest.firefox.json` as its manifest.json
(Manifest V2: Mozilla documents it as the safer choice for Firefox for Android). Sign it on addons.mozilla.org as "unlisted" to install it on a phone.
"""
import pathlib
import zipfile

ROOT = pathlib.Path(__file__).resolve().parent
SHARED = ["lib.js", "page_scripts.js", "content.js", "job.js", "overlay.js", "autorun.js", "runner.js", "background.js", "panel.html", "panel.js", "panel.css", "offscreen.html", "offscreen.js"]


def build(name, manifest):
    out = ROOT / "dist" / f"voyage-assistant-{name}.zip"
    out.parent.mkdir(exist_ok=True)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.write(ROOT / manifest, "manifest.json")
        for f in SHARED:
            z.write(ROOT / f, f)
    return out


if __name__ == "__main__":
    for name, manifest in (("chrome", "manifest.json"), ("firefox", "manifest.firefox.json")):
        print(build(name, manifest))
