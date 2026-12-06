"""SEC-01 L-7: the vendored Chart.js is the pinned version, byte for byte, and the site loads it
from this origin only. A change to the file must update the pin here on purpose."""

from __future__ import annotations

import hashlib
import re
from pathlib import Path

SITE = Path(__file__).resolve().parents[2] / "site"
CHART = SITE / "vendor" / "chartjs-4.4.7" / "chart.umd.min.js"
CHART_VERSION = "4.4.7"
CHART_SHA256 = "206b6e8bb00fc7bba2c7ee80ca41db3e9e05ba7be0aa35abeba9cfd5357f5d0e"


def test_the_vendored_chart_js_is_the_pinned_version():
    data = CHART.read_bytes()
    assert hashlib.sha256(data).hexdigest() == CHART_SHA256
    text = data.decode("utf-8")
    assert f"chart.js@{CHART_VERSION}/dist/chart.umd.js" in text[:400]  # the build's banner
    assert f'static version="{CHART_VERSION}"' in text  # Chart.version at run time
    assert (CHART.parent / "LICENSE.md").is_file()


def test_the_site_loads_chart_js_from_this_origin_only():
    refs = []
    for f in list(SITE.rglob("*.js")) + list(SITE.rglob("*.html")):
        if "vendor" in f.parts:
            continue
        text = f.read_text("utf-8", errors="replace")
        refs += re.findall(r"""['"]([^'"]*chart(?:\.umd)?(?:\.min)?\.js)['"]""", text, re.I)
        assert not re.search(r"(jsdelivr|unpkg|cdnjs)\.[a-z]+/[^'\"]*chart", text, re.I), f
    assert refs and set(refs) == {f"/vendor/chartjs-{CHART_VERSION}/chart.umd.min.js"}, refs
