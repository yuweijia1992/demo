#!/usr/bin/env python3
"""Static smoke tests for the investment control center HTML and inline JavaScript."""
from html.parser import HTMLParser
from pathlib import Path
import re
import subprocess
import tempfile

PAGE = Path("articles/investment-control-center.html")

class PageParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids = []
        self.inline_scripts = []
        self._in_inline_script = False
        self._script_parts = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if "id" in attrs:
            self.ids.append(attrs["id"])
        if tag.lower() == "script":
            self._in_inline_script = "src" not in attrs
            self._script_parts = []

    def handle_data(self, data):
        if self._in_inline_script:
            self._script_parts.append(data)

    def handle_endtag(self, tag):
        if tag.lower() == "script" and self._in_inline_script:
            self.inline_scripts.append("".join(self._script_parts))
            self._in_inline_script = False
            self._script_parts = []

html = PAGE.read_text(encoding="utf-8")
parser = PageParser()
parser.feed(html)
parser.close()

duplicates = sorted({x for x in parser.ids if parser.ids.count(x) > 1})
if duplicates:
    raise SystemExit(f"Duplicate HTML IDs: {duplicates}")

id_set = set(parser.ids)
selectors = set(re.findall(r"""\$\(['"]([A-Za-z][A-Za-z0-9_-]*)['"]\)""", "\\n".join(parser.inline_scripts)))
missing = sorted(selectors - id_set)
if missing:
    raise SystemExit(f"JavaScript references missing HTML IDs: {missing}")

required = {
    "calcBtn", "saveBtn", "exportBtn", "resetBtn", "addRebBtn",
    "exportRebBtn", "macroRefreshBtn", "simBtn", "simChart", "simRows",
    "fireBlock", "fireComparisonStatus", "fireSample", "fireInitial",
    "firePaths", "fireComparisonRows", "fireComparisonFootnote",
    "sleeveCnBroad", "sleeveCnDividend", "sleeveHK", "sleeveUS", "regionalRows", "regionalBar",
}
missing_required = sorted(required - id_set)
if missing_required:
    raise SystemExit(f"Required control center elements missing: {missing_required}")

js_source = "\\n".join(parser.inline_scripts)
# The four equity sleeves must preserve the user's approved 20:14:8:10 split.
for token in ("20/52", "14/52", "8/52", "10/52", "20%风险预算检查"):
    if token not in html:
        raise SystemExit(f"Approved equity sleeve / risk-budget rule missing: {token}")
for obsolete in ("regionCN", "regionHK", "regionUS", "regionDev", "regionEM"):
    if obsolete in html:
        raise SystemExit(f"Obsolete regional allocation field remains: {obsolete}")
# The live dashboard must consume the audited FIRE JSON, not only the local deterministic calculator.
for token in ("fire_comparison_42_45_52_common_paths", "investment-portfolio-stress-fire-estimated.json", "估计/代理数据层",
              "loadFireComparison", "renderFireComparison", "PASS_COMMON_SAMPLE_PROXY"):
    if token not in html:
        raise SystemExit(f"FIRE comparison dashboard integration missing: {token}")
if "cache:'no-store'" not in html and 'cache:"no-store"' not in html:
    raise SystemExit("FIRE comparison fetch must bypass stale browser cache")
button_ids = set(re.findall(r"""<button\b[^>]*\bid=["']([^"']+)["']""", html, re.IGNORECASE))
unwired = []
for button_id in sorted(button_ids - {"themeToggle"}):
    pattern = r"""\$\(['"]""" + re.escape(button_id) + r"""['"]\)\.(?:onclick|addEventListener)"""
    if not re.search(pattern, js_source):
        unwired.append(button_id)
if unwired:
    raise SystemExit(f"Buttons without JavaScript handlers: {unwired}")

with tempfile.NamedTemporaryFile("w", suffix=".js", encoding="utf-8", delete=False) as tmp:
    tmp.write("\n".join(parser.inline_scripts))
    js_path = tmp.name

try:
    subprocess.run(["node", "--check", js_path], check=True)
finally:
    Path(js_path).unlink(missing_ok=True)

# Also exercise the companion decision engine, which consumes the same browser-stored holdings.
decision_page = Path("articles/investment-decision-engine.html")
decision_html = decision_page.read_text(encoding="utf-8")
decision_parser = PageParser()
decision_parser.feed(decision_html)
decision_parser.close()
decision_duplicates = sorted({x for x in decision_parser.ids if decision_parser.ids.count(x) > 1})
if decision_duplicates:
    raise SystemExit(f"Decision engine has duplicate HTML IDs: {decision_duplicates}")

decision_ids = set(decision_parser.ids)
decision_js = "\\n".join(decision_parser.inline_scripts)
decision_selectors = set(re.findall(r"""\$\(['"]([A-Za-z][A-Za-z0-9_-]*)['"]\)""", decision_js))
decision_missing = sorted(decision_selectors - decision_ids)
if decision_missing:
    raise SystemExit(f"Decision engine references missing HTML IDs: {decision_missing}")

decision_required = {"exportAll", "calcRisk", "saveInputs", "runDecision", "saveDecision", "exportLog", "clearLog"}
if decision_required - decision_ids:
    raise SystemExit(f"Decision engine controls missing: {sorted(decision_required - decision_ids)}")

decision_buttons = set(re.findall(r"""<button\b[^>]*\bid=["']([^"']+)["']""", decision_html, re.IGNORECASE))
decision_unwired = []
for button_id in sorted(decision_buttons):
    pattern = r"""\$\(['"]""" + re.escape(button_id) + r"""['"]\)\.(?:onclick|addEventListener)"""
    if not re.search(pattern, decision_js):
        decision_unwired.append(button_id)
if decision_unwired:
    raise SystemExit(f"Decision engine buttons without handlers: {decision_unwired}")

with tempfile.NamedTemporaryFile("w", suffix=".js", encoding="utf-8", delete=False) as tmp:
    tmp.write(decision_js)
    decision_js_path = tmp.name
try:
    subprocess.run(["node", "--check", decision_js_path], check=True)
finally:
    Path(decision_js_path).unlink(missing_ok=True)

print(f"PASS: control center {len(id_set)} IDs/{len(selectors)} selectors; decision engine {len(decision_ids)} IDs/{len(decision_selectors)} selectors; both inline scripts parse and all buttons are wired.")
