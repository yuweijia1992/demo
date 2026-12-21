#!/usr/bin/env python3
"""Build an auditable snapshot of current and officially reported delisted A-shares.

This is a security-register foundation only. It is NOT a point-in-time monthly
universe and does not itself supply historical prices, dividends, delisting
proceeds, merger consideration or historical index constituents.
"""
from __future__ import annotations

import csv
import hashlib
import json
import re
import requests
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import akshare as ak

# Bound requests to public exchange endpoints so a stalled source cannot hang CI.
_original_session_request = requests.sessions.Session.request
def _request_with_timeout(self, method, url, **kwargs):
    requested = kwargs.get("timeout")
    if requested is None:
        kwargs["timeout"] = 20
    elif isinstance(requested, (int, float)) and requested > 20:
        kwargs["timeout"] = 20
    elif isinstance(requested, tuple):
        kwargs["timeout"] = tuple(min(20, x) for x in requested)
    return _original_session_request(self, method, url, **kwargs)
requests.sessions.Session.request = _request_with_timeout

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data/valuation-return-study"
RAW = OUT / "raw" / "security-register"
SOURCE_URLS = {
    "sse_current": "https://www.sse.com.cn/assortment/stock/list/share/",
    "szse_current": "https://www.szse.cn/market/product/stock/list/index.html",
    "sina_spot_fallback": "http://vip.stock.finance.sina.com.cn/mkt/#hs_a",
    "bse_current": "https://www.bse.cn/nq/listedcompany.html",
    "sse_delisted": "https://www.sse.com.cn/assortment/stock/list/delisting/",
    "szse_delisted": "https://www.szse.cn/market/stock/suspend/index.html",
}


def sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def call_choice(fn, choices):
    errors = []
    for value in choices:
        for keyword in ("symbol", "indicator"):
            try:
                return fn(**{keyword: value})
            except TypeError as exc:
                errors.append(repr(exc))
            except Exception as exc:
                errors.append(repr(exc))
                break
    raise RuntimeError(f"{fn.__name__} failed for all supported choices: {errors[-3:]}")


def call_noarg(fn):
    try:
        return fn()
    except Exception as exc:
        raise RuntimeError(f"{fn.__name__} failed: {exc}") from exc


def find_col(df, candidates):
    for name in candidates:
        if name in df.columns:
            return name
    return None


def safe_date(value):
    if value is None or str(value).strip() in ("", "-", "nan", "None"):
        return ""
    return str(value).strip()[:10]


def canonical_code(value):
    text = str(value or "").strip()
    if re.fullmatch(r"\d+\.0+", text):
        text = text.split(".", 1)[0]
    digits = re.sub(r"\D", "", text)
    return digits.zfill(6) if digits else ""


def is_a_share_code(exchange, code):
    if len(code) != 6 or not code.isdigit():
        return False
    if exchange == "SSE":
        return code.startswith(("600", "601", "603", "605", "688", "689"))
    if exchange == "SZSE":
        return code.startswith(("000", "001", "002", "003", "300", "301"))
    if exchange == "BSE":
        return code.startswith(("4", "8", "92"))
    return False


def normalize_current(df, exchange, source_key):
    if df is None or df.empty:
        raise RuntimeError(f"{source_key} returned an empty current listing table")
    code_col = find_col(df, ("证券代码", "A股代码", "代码", "公司代码", "股票代码", "code", "symbol"))
    name_col = find_col(df, ("证券简称", "A股简称", "简称", "公司简称", "股票简称", "名称", "name", "stock_name"))
    date_col = find_col(df, ("A股上市日期", "上市日期", "上市时间"))
    if not code_col or not name_col:
        raise RuntimeError(f"{source_key} columns not recognized: {list(df.columns)}")
    out = []
    for _, row in df.iterrows():
        code = canonical_code(row.get(code_col))
        if not is_a_share_code(exchange, code):
            continue
        out.append({
            "exchange": exchange,
            "security_code": code,
            "security_id": f"{code}.{ {'SSE':'SH','SZSE':'SZ','BSE':'BJ'}[exchange] }",
            "security_name": str(row.get(name_col, "")).strip(),
            "listing_date": safe_date(row.get(date_col)) if date_col else "",
            "suspension_date": "",
            "exit_date": "",
            "record_type": "current_listed",
            "source_key": source_key,
            "source_url": SOURCE_URLS[source_key],
        })
    return out


def normalize_delisted(df, exchange, source_key, status):
    if df is None or df.empty:
        return []
    code_col = find_col(df, ("原公司代码", "证券代码", "公司代码", "股票代码", "代码"))
    name_col = find_col(df, ("原公司简称", "证券简称", "公司简称", "股票简称", "简称"))
    list_col = find_col(df, ("上市日期", "A股上市日期"))
    # "暂停上市日期" is not the legal delisting/termination date.
    # Keep it separately and never promote it to an exit date.
    exit_col = find_col(df, ("终止上市日期", "摘牌日期", "退市日期"))
    suspension_col = find_col(df, ("暂停上市日期", "停牌日期"))
    if not code_col or not name_col:
        raise RuntimeError(f"{source_key} columns not recognized: {list(df.columns)}")
    # Shanghai's official all-market list can contain B shares with '-' in the
    # original A-share code field. Those are deliberately excluded here.
    out = []
    for _, row in df.iterrows():
        code = canonical_code(row.get(code_col))
        if not is_a_share_code(exchange, code):
            continue
        out.append({
            "exchange": exchange,
            "security_code": code,
            "security_id": f"{code}.{ {'SSE':'SH','SZSE':'SZ','BSE':'BJ'}[exchange] }",
            "security_name": str(row.get(name_col, "")).strip(),
            "listing_date": safe_date(row.get(list_col)) if list_col else "",
            "suspension_date": safe_date(row.get(suspension_col)) if suspension_col else "",
            "exit_date": safe_date(row.get(exit_col)) if exit_col and status == "officially_delisted" else "",
            "record_type": status,
            "source_key": source_key,
            "source_url": SOURCE_URLS[source_key],
        })
    return out


def save_raw(df, key):
    RAW.mkdir(parents=True, exist_ok=True)
    path = RAW / f"{key}.csv"
    df.to_csv(path, index=False, encoding="utf-8-sig")
    return {"file": str(path.relative_to(ROOT)), "rows": int(len(df)), "sha256": sha(path)}


def load_recent_complete_register(max_age_days=7):
    """Reuse the entire recent register only when its CSV and every raw source hash match."""
    audit_path = OUT / "historical-security-master-audit.json"
    csv_path = OUT / "historical-security-master.csv"
    if not audit_path.is_file() or not csv_path.is_file():
        return None
    try:
        previous = json.loads(audit_path.read_text(encoding="utf-8"))
        generated = datetime.fromisoformat(previous["generated_at_utc"].replace("Z", "+00:00"))
        age_days = (datetime.now(timezone.utc) - generated).total_seconds() / 86400
        if age_days < 0 or age_days > max_age_days or previous.get("schema_version") != "2.0.0":
            return None
        if sha(csv_path) != previous.get("output_sha256"):
            return None
        source_files = previous.get("source_files") or {}
        for meta in source_files.values():
            source_path = ROOT / meta.get("file", "")
            if not source_path.is_file() or sha(source_path) != meta.get("sha256"):
                return None
        return previous
    except Exception:
        return None


def load_recent_source_snapshots(max_age_days=7):
    """Reuse a recent, hash-verified source snapshot to avoid repeated spot/API calls."""
    audit_path = OUT / "historical-security-master-audit.json"
    if not audit_path.exists():
        return {}, {}, None, {}
    try:
        previous = json.loads(audit_path.read_text(encoding="utf-8"))
        generated = datetime.fromisoformat(previous["generated_at_utc"].replace("Z", "+00:00"))
        age_days = (datetime.now(timezone.utc) - generated).total_seconds() / 86400
        if age_days < 0 or age_days > max_age_days:
            return {}, {}, None, {}
        snapshots, manifests = {}, {}
        for key, meta in (previous.get("source_files") or {}).items():
            path = ROOT / meta.get("file", "")
            if not path.is_file() or sha(path) != meta.get("sha256"):
                continue
            try:
                frame = pd.read_csv(path, dtype=str, keep_default_na=False)
                if frame.empty:
                    continue
                snapshots[key] = frame
                manifests[key] = meta
            except Exception:
                continue
        return snapshots, manifests, previous.get("generated_at_utc"), previous.get("source_errors", {})
    except Exception:
        return {}, {}, None, {}


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    complete_cache = load_recent_complete_register(max_age_days=7)
    if complete_cache is not None:
        print(json.dumps({
            "status": "SNAPSHOT_REGISTER_REUSED",
            "reused_from_audit_generated_at_utc": complete_cache.get("generated_at_utc"),
            "record_count": complete_cache.get("record_count"),
            "source_files": complete_cache.get("source_files"),
            "output_file": complete_cache.get("output_file"),
            "output_sha256": complete_cache.get("output_sha256"),
            "source_hashes_verified": True,
        }, ensure_ascii=False, indent=2))
        return

    sources, cached_manifests, cached_generated_at, previous_errors = load_recent_source_snapshots()
    errors = {}
    calls = [
        ("sse_main_a", lambda: call_choice(ak.stock_info_sh_name_code, ("主板A股",))),
        ("sse_star_a", lambda: call_choice(ak.stock_info_sh_name_code, ("科创板",))),
        ("szse_a", lambda: call_choice(ak.stock_info_sz_name_code, ("A股列表",))),
        ("bse_a", lambda: call_noarg(ak.stock_info_bj_name_code)),
        ("sse_delisted", lambda: call_choice(ak.stock_info_sh_delist, ("全部",))),
        ("szse_delisted", lambda: call_choice(ak.stock_info_sz_delist, ("终止上市公司",))),
        ("szse_suspended", lambda: call_choice(ak.stock_info_sz_delist, ("暂停上市公司",))),
    ]
    for key, getter in calls:
        # If a fresh hash-verified all-SZSE fallback is cached, do not immediately
        # re-hit a recently unavailable official XLSX endpoint.
        if key in sources:
            continue
        if key == "szse_a" and "szse_a_fallback" in sources:
            errors[key] = "not retried: reusing recent verified SZSE fallback snapshot"
            continue
        try:
            sources[key] = getter()
            if sources[key] is None:
                raise RuntimeError("provider returned None")
        except Exception as exc:
            errors[key] = repr(exc)

    # The official SZSE XLSX endpoint may be temporarily unavailable.
    # Use one Sina all-A-share snapshot as a secondary source. Do not repeatedly
    # poll spot interfaces: Sina documents temporary IP blocking on repeated calls.
    szse_spot_fallback_key = ""
    if "szse_a" not in sources:
        if "szse_a_fallback" in sources:
            szse_spot_fallback_key = "sina_spot_fallback"
        else:
            try:
                fallback = call_noarg(ak.stock_zh_a_spot_sina)
                if fallback is None or fallback.empty:
                    raise RuntimeError("Sina current A-share spot list was empty")
                sources["szse_a_fallback"] = fallback
                szse_spot_fallback_key = "sina_spot_fallback"
            except Exception as exc:
                errors["szse_a_fallback"] = repr(exc)

    required = ("sse_main_a", "sse_star_a", "sse_delisted", "szse_delisted")
    missing_required = [key for key in required if key not in sources]
    if "szse_a" not in sources and "szse_a_fallback" not in sources:
        missing_required.append("szse_a_or_sina_fallback")
    if missing_required:
        raise SystemExit("Required listing sources failed: " + ", ".join(missing_required) + "; details=" + json.dumps(errors, ensure_ascii=False))

    raw_manifest = {}
    for key, df in sources.items():
        if key in cached_manifests:
            raw_manifest[key] = cached_manifests[key]
        else:
            raw_manifest[key] = save_raw(df, key)

    records = []
    records.extend(normalize_current(sources["sse_main_a"], "SSE", "sse_current"))
    records.extend(normalize_current(sources["sse_star_a"], "SSE", "sse_current"))
    if "szse_a" in sources:
        records.extend(normalize_current(sources["szse_a"], "SZSE", "szse_current"))
    elif "szse_a_fallback" in sources:
        records.extend(normalize_current(sources["szse_a_fallback"], "SZSE", szse_spot_fallback_key))
    if "bse_a" in sources:
        records.extend(normalize_current(sources["bse_a"], "BSE", "bse_current"))
    records.extend(normalize_delisted(sources["sse_delisted"], "SSE", "sse_delisted", "officially_delisted"))
    records.extend(normalize_delisted(sources["szse_delisted"], "SZSE", "szse_delisted", "officially_delisted"))
    if "szse_suspended" in sources:
        records.extend(normalize_delisted(sources["szse_suspended"], "SZSE", "szse_delisted", "suspension_list_record"))

    # Preserve separate status rows where a code may appear in more than one
    # official list. De-duplicate only exact exchange/code/list-date/status rows.
    dedup = {}
    for r in records:
        key = (r["exchange"], r["security_code"], r["listing_date"], r["record_type"], r.get("suspension_date", ""), r["exit_date"])
        dedup[key] = r
    records = sorted(dedup.values(), key=lambda r: (r["exchange"], r["security_code"], r["listing_date"], r["record_type"]))

    out_csv = OUT / "historical-security-master.csv"
    fields = ["exchange", "security_code", "security_id", "security_name", "listing_date",
              "suspension_date", "exit_date", "record_type", "source_key", "source_url"]
    with out_csv.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        writer.writerows(records)

    counts = Counter((r["exchange"], r["record_type"]) for r in records)
    audit = {
        "schema_version": "2.0.0",
        "status": "SNAPSHOT_REGISTER_ONLY",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "provider": "AKShare exchange listing and delisting interfaces",
        "source_files": raw_manifest,
        "source_errors": errors,
        "source_snapshots_reused": sorted(set(sources) & set(cached_manifests)),
        "source_snapshots_reused_from_audit_generated_at_utc": cached_generated_at,
        "szse_current_source": "official_szse" if "szse_a" in sources else szse_spot_fallback_key,
        "szse_current_listing_dates_available": "szse_a" in sources,
        "record_count": len(records),
        "counts_by_exchange_and_record_type": {
            f"{exchange}:{kind}": count for (exchange, kind), count in sorted(counts.items())
        },
        "missing_listing_date_rows": sum(not r["listing_date"] for r in records),
        "official_delisted_rows_missing_exit_date": sum(
            r["record_type"] == "officially_delisted" and not r["exit_date"] for r in records
        ),
        "official_delisted_rows_with_suspension_date_only": sum(
            r["record_type"] == "officially_delisted" and bool(r.get("suspension_date")) and not r["exit_date"] for r in records
        ),
        "historical_coverage_gaps": [
            "This is a current snapshot of official current/delisted/suspended lists, not a complete dated constituent universe for each historical month.",
            "A historical Beijing Stock Exchange delisting source is not included in this initial AKShare source set.",
            "Mergers, share swaps, privatizations, bankruptcies, relistings and post-delisting cash recoveries require event-level reconciliation.",
            "Names and codes can change; this initial extract does not reconstruct all historical aliases or issuer succession relationships.",
            "Delisted securities still require historical price/dividend/action data before their investment returns can be calculated."
        ],
        "point_in_time_monthly_universe_ready": False,
        "delisted_security_returns_ready": False,
        "output_file": str(out_csv.relative_to(ROOT)),
        "output_sha256": sha(out_csv),
    }
    audit_path = OUT / "historical-security-master-audit.json"
    audit_path.write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(audit, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
