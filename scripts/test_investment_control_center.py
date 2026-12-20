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
selectors = set(re.findall(r"\$\(['\"]([A-Za-z][A-Za-z0-9_-]*)['\"]\)", "\n".join(parser.inline_scripts)))
missing = sorted(selectors - id_set)
if missing:
    raise SystemExit(f"JavaScript references missing HTML IDs: {missing}")

required = {
    "calcBtn", "saveBtn", "exportBtn", "resetBtn", "addRebBtn",
    "exportRebBtn", "macroRefreshBtn", "simBtn", "simChart", "simRows",
}
missing_required = sorted(required - id_set)
if missing_required:
    raise SystemExit(f"Required control center elements missing: {missing_required}")

js_source = "\\n".join(parser.inline_scripts)
button_ids = set(re.findall(r'<button\\b[^>]*\\bid=["\\']([^"\\']+)["\\']', html, re.IGNORECASE))
unwired = []
for button_id in sorted(button_ids - {"themeToggle"}):
    pattern = rf"\\$\\(['\\"]{re.escape(button_id)}['\\"]\\)\\.(?:onclick|addEventListener)"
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

print(f"PASS: {len(id_set)} unique HTML IDs; {len(selectors)} static JS selectors; inline JavaScript syntax valid.")
