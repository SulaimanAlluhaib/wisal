"""The demo console's scripts must parse.

8 Dec: an apostrophe inside a single-quoted string ('today's') broke the whole
console script, and every figure showed 0. The browser was the only thing that
noticed. node --check catches it in under a second.
"""
import re
import shutil
import subprocess
from pathlib import Path

import pytest

LAB = Path(__file__).resolve().parents[2] / "v3" / "demo-lab"
NODE = shutil.which("node")


@pytest.mark.skipif(NODE is None, reason="node is not installed")
@pytest.mark.parametrize("page", ["option-d-console.html"])
def test_inline_script_parses(page, tmp_path):
    html = (LAB / page).read_text(encoding="utf-8")
    for i, body in enumerate(re.findall(r"<script>(.*?)</script>", html, re.S)):
        js = tmp_path / f"{page}.{i}.js"
        js.write_text(body, encoding="utf-8")
        run = subprocess.run([NODE, "--check", str(js)], capture_output=True, text=True)
        assert run.returncode == 0, run.stderr


@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_lab_js_parses():
    run = subprocess.run([NODE, "--check", str(LAB / "lab.js")], capture_output=True, text=True)
    assert run.returncode == 0, run.stderr


def test_money_totals_use_the_proven_line_value():
    """Revenue figures over the base are lines x profile.LINE_VALUE_SAR (a published price), never the synthetic
    per-line spend (8 Dec: the synthetic mix averaged SAR 70, above Zain's blended ARPU, postpaid included)."""
    import json

    from backend import profile

    text = (LAB / "world.js").read_text(encoding="utf-8")
    w = json.loads(text[text.index("{"):text.rstrip().rstrip(";").rindex("}") + 1])
    v = profile.LINE_VALUE_SAR
    assert w["line_value"] == v
    assert w["risk"] == round(w["risk_lines"] * v)
    assert w["gone_sar"] == round(w["gone"] * v)
    assert w["capacity"]["today_sar"] == round(w["capacity"]["today"] * v)
