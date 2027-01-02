#!/usr/bin/env python3
"""Regression tests: financial zero values must not be treated as missing."""
from scripts.fetch_all_a_share_financial_snapshot import first_number, first_present

assert first_number(0, 12) == 0
assert first_number(None, "", 0, 12) == 0
assert first_number("0", "12") == 0
assert first_number("not-a-number", 0) == 0
assert first_number(None, "") is None
assert first_present(0, 12) == 0
assert first_present(None, "", 0, 12) == 0
print("PASS: valid zero observations are preserved by numeric and general source coalescing")
