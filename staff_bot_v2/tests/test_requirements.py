# -*- coding: utf-8 -*-
"""The service's image installs `requirements.staff_bot_v2.txt`, not the whole repo's `requirements.txt`. This proves that
every third-party module the bot's runtime code imports is covered there, so a new import can't pass the tests here (where
everything is installed) and then fail to start on Railway with "No module named X"."""
import ast
import os
import re
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
PACKAGE = os.path.join(ROOT, "staff_bot_v2")
# import name -> the pip package that provides it
PIP_NAME = {"PIL": "pillow", "psycopg": "psycopg", "psycopg2": "psycopg2-binary", "google": "google-genai", "yaml": "pyyaml"}
# imported inside a function, for a provider production doesn't use (llm.py's OpenAI and Google adapters)
LAZY_AND_UNUSED_IN_PRODUCTION = {"openai", "google"}
# development or evaluation only: never imported by the service
NOT_RUNTIME = {"dotenv", "pytest", "moto", "twilio_test"}
# modules of this repository that the image carries beside `staff_bot_v2` (the legacy scrapers `portal_platforms` runs: `providers/`, `browser_agent.py`); their own third-party imports are listed below by hand
REPO_MODULES = {"providers", "browser_agent"}
# pins that differ ON PURPOSE: the old bot's requirements.txt pins playwright 1.47.0 for its scrapers; the staff-bot worker runs 1.64 (measured 2026-11-03), on which the Steel runner was built and tested
DIFFERENT_ON_PURPOSE = {"playwright"}


def _requirements() -> set[str]:
    names = set()
    with open(os.path.join(ROOT, "requirements.staff_bot_v2.txt"), encoding="utf-8") as f:
        for line in f:
            line = line.split("#")[0].strip()
            if line:
                names.add(re.split(r"[\[<>=~!;\s]", line)[0].lower().replace("_", "-"))
    return names


def _third_party_imports() -> dict[str, str]:
    found = {}
    for folder, dirs, files in os.walk(PACKAGE):
        dirs[:] = [d for d in dirs if d not in ("tests", "__pycache__")]
        for name in files:
            if not name.endswith(".py") or name == "dev.py":  # dev.py is only for disposable test databases
                continue
            path = os.path.join(folder, name)
            for node in ast.walk(ast.parse(open(path, encoding="utf-8").read())):
                modules = [a.name for a in node.names] if isinstance(node, ast.Import) else \
                          [node.module] if isinstance(node, ast.ImportFrom) and node.module and node.level == 0 else []
                for module in modules:
                    top = module.split(".")[0]
                    if top in sys.stdlib_module_names or top in ("staff_bot_v2", "db", "__future__") or top in REPO_MODULES:
                        continue
                    found.setdefault(top, os.path.relpath(path, ROOT))
    return found


def test_every_third_party_module_the_runtime_imports_is_in_the_service_requirements():
    have = _requirements()
    provided = have | ({"botocore"} if "boto3" in have else set())  # boto3 brings botocore
    missing = {top: where for top, where in _third_party_imports().items()
               if top not in LAZY_AND_UNUSED_IN_PRODUCTION | NOT_RUNTIME
               and PIP_NAME.get(top, top).lower().replace("_", "-") not in provided}
    assert not missing, f"imported by the service but not in requirements.staff_bot_v2.txt: {missing}"


def test_the_check_itself_can_fail(tmp_path, monkeypatch):
    """A requirements file without boto3 must be reported, or the check above proves nothing."""
    import staff_bot_v2.tests.test_requirements as me
    monkeypatch.setattr(me, "_requirements", lambda: {"flask", "twilio"})
    imports = me._third_party_imports()
    assert "boto3" in imports and "boto3" not in me._requirements()


def test_what_production_installs_is_a_subset_of_the_repos_requirements_pins():
    """The two files must not disagree on a pinned version."""
    def pins(path):
        out = {}
        for line in open(os.path.join(ROOT, path), encoding="utf-8"):
            line = line.split("#")[0].strip()
            if line and re.search(r"[<>=]", line):
                out[re.split(r"[\[<>=~!;\s]", line)[0].lower()] = line.replace(" ", "")
        return out
    root_pins, slim_pins = pins("requirements.txt"), pins("requirements.staff_bot_v2.txt")
    assert {k: v for k, v in slim_pins.items() if k in root_pins and root_pins[k] != v and k not in DIFFERENT_ON_PURPOSE} == {}
