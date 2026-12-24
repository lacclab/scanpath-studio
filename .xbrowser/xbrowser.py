"""pytest plugin: run tests/test_browser_smoke.py in the engine named by XB."""
import os
from playwright.sync_api import Locator
from tests import test_browser_smoke as smoke

XB = os.environ["XB"]


def _launch(pw, **options):
    if XB == "edge":
        return pw.chromium.launch(channel="msedge", **options)
    options.pop("ignore_default_args", None)
    return getattr(pw, XB).launch(**options)


smoke._launch = _launch
