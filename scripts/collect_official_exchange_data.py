#!/usr/bin/env python3
"""Keyless collection from official SSE/SZSE public endpoints.

Publishes daily market-wide margin summaries and daily shares for six broad ETFs.
Every source row is retained with its exchange/date; no synthetic values are filled.
"""
from __future__ import annotations
import io, json, time, hashlib, random, csv, re
from concurrent.futures import ThreadPoolExecutor, as_completed
from threading import local, Lock
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urljoin
from bs4 import BeautifulSoup
import requests
from openpyxl import load_workbook

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "contrarian"
OUT.mkdir(parents=True, exist_ok=True)
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/132.0 Safari/537.36"
ETF_CODES = {"510300","510500","510050","159915","512100","588000"}
TODAY = datetime.now(timezone.utc).date()
SSE_ETF_START = date(2012,1,1)
# SZSE's public ETF-size endpoint is rolling-history; never assume it retains
# the entire archive back to the 2016 date used by older collectors.
SZSE_ETF_START = max(date(2016,8,3), date(TODAY.year-10,TODAY.month,TODAY.day))
ETF_LISTING_DATES = {
  "510050":"2005-02-23","510300":"2012-05-28","510500":"2013-03-15",
  "159915":"2011-09-20","512100":"2016-11-04","588000":"2020-11-16"
}
ETF_OFFICIAL_STARTS = {
  "510050":"2012-01-01","510300":"2012-05-28","510500":"2013-03-15",
  "159915":"2016-12-08","512100":"2016-11-04","588000":"2020-11-16"
}
ETF_SSE_CODES = {"510300","510500","510050","512100","588000"}
MARGIN_START = date(2010,3,31)
S = requests.Session()
S.headers.update({"User-Agent":UA})
_THREAD_LOCAL = local()

def thread_session():
    if not hasattr(_THREAD_LOCAL, "session"):
        session = requests.Session()
        session.headers.update({"User-Agent":UA})
        _THREAD_LOCAL.session = session
    return _THREAD_LOCAL.session

def get_json(url, params, referer, session=None):
    last=None
    client=session or S
    for attempt in range(6):
        try:
            r=client.get(url,params=params,headers={"Referer":referer},timeout=45)
            r.raise_for_status()
            return r.json()
        except Exception as exc:
            last=exc
            if attempt==5: break
            time.sleep(min(20,2**attempt)+random.random()*.5)
    raise RuntimeError(f"GET failed after retries: {url}: {last}")

_SZSE_RATE_LOCK = Lock()
_SZSE_NEXT_REQUEST_AT = 0.0
SZSE_MIN_REQUEST_GAP_SECONDS = 0.55

def get_szse_json(url, params, referer, session=None):
    """Rate-limited SZSE daily request; retry once per date without burst traffic."""
    global _SZSE_NEXT_REQUEST_AT
    client = session or S
    last = None
    for attempt in range(2):
        with _SZSE_RATE_LOCK:
            wait = _SZSE_NEXT_REQUEST_AT - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            _SZSE_NEXT_REQUEST_AT = time.monotonic() + SZSE_MIN_REQUEST_GAP_SECONDS
        try:
            response = client.get(
                url,
                params=params,
                headers={"Referer": referer},
                timeout=10,  # fail fast on unresponsive dates; retries/checkpoints preserve gaps
            )
            response.raise_for_status()
            return response.json()
        except Exception as exc:
            last = exc
            if attempt == 0:
                time.sleep(1.0 + random.random() * 0.5)
    raise RuntimeError(f"SZSE GET failed after rate-limited retries: {url}: {last}")


def sha(b): return hashlib.sha256(b).hexdigest()

def sse_margin():
    """Fetch SSE public historical margin summary; keep the known-good RZRQ_HZ_INFO probe."""
    url = "https://query.sse.com.cn/commonSoaQuery.do"
    candidates = [
        {
            "sqlId": "RZRQ_HZ_INFO",
            "isPagination": "false",
            "beginDate": MARGIN_START.isoformat(),
            "endDate": TODAY.isoformat(),
        },
        {
            "sqlId": "RZRQ_HZ_INFO",
            "isPagination": "false",
            "beginDate": MARGIN_START.strftime("%Y%m%d"),
            "endDate": TODAY.strftime("%Y%m%d"),
        },
        {"sqlId": "RZRQ_HZ_INFO", "isPagination": "false"},
    ]
    diagnostics = []

    def number(value, label, required=True):
        if value is None:
            if required:
                raise ValueError(f"SSE margin missing {label}")
            return 0.0
        raw = str(value).replace(",", "").replace("&nbsp;", "").strip()
        if raw in ("", "-", "--", "—", "null", "None"):
            if required:
                raise ValueError(f"SSE margin blank {label}: {raw!r}")
            return 0.0
        try:
            out = float(raw)
        except ValueError:
            raise ValueError(f"SSE margin non-numeric {label}: {raw!r}")
        if not (out >= 0 and out < 1e15):
            raise ValueError(f"SSE margin implausible {label}: {out}")
        return out

    for params in candidates:
        payload = get_json(
            url, params,
            "https://www.sse.com.cn/market/othersdata/margin/detail/",
        )
        if payload is None:
            diagnostics.append({"params": params, "response_type": "null"})
            continue
        if isinstance(payload, list):
            rows = payload
        elif isinstance(payload, dict):
            rows = (
                payload.get("result")
                or payload.get("data")
                or (payload.get("pageHelp") or {}).get("data")
                or []
            )
            if isinstance(rows, dict):
                rows = rows.get("data") or rows.get("result") or []
        else:
            rows = []

        out = []
        for idx, row in enumerate(rows):
            if isinstance(row, dict):
                date_value = next(
                    (row[k] for k in (
                        "信用交易日期", "opDate", "tradingDate", "tradeDate",
                        "TRADE_DATE", "date",
                    ) if row.get(k)),
                    None,
                )
                bal = next(
                    (row[k] for k in ("融资余额(元)", "融资余额", "rzye", "financingBalance") if row.get(k) is not None),
                    None,
                )
                buy = next(
                    (row[k] for k in ("融资买入额(元)", "融资买入额", "rzmre", "financingBuy") if row.get(k) is not None),
                    None,
                )
                short_bal = next(
                    (row[k] for k in ("融券余量金额(元)", "融券余额(元)", "融券余量金额", "rqylje", "shortBalance") if row.get(k) is not None),
                    None,
                )
                short_vol = next(
                    (row[k] for k in ("融券余量", "rqyl", "shortVolume") if row.get(k) is not None),
                    0,
                )
                short_sell = next(
                    (row[k] for k in ("融券卖出量(股/份)", "融券卖出量", "rqmcl", "shortSellVolume") if row.get(k) is not None),
                    0,
                )
                total = next(
                    (row[k] for k in ("融资融券余额(元)", "融资融券余额", "rzrqye", "rzrqjyzl", "marginBalance") if row.get(k) is not None),
                    None,
                )
            elif isinstance(row, (list, tuple)) and len(row) >= 13:
                date_value = row[1]
                short_sell = row[3]
                short_vol = row[4]
                short_bal = row[5]
                buy = row[8]
                total = row[9]
                bal = row[10]
            elif isinstance(row, (list, tuple)) and len(row) >= 5:
                date_value = row[0]
                bal, buy, short_vol, short_bal = row[1:5]
                short_sell = row[5] if len(row) > 5 else 0
                total = row[6] if len(row) > 6 else None
            else:
                continue

            raw_date = str(date_value or "").strip().replace("/", "-")
            dt = raw_date[:10]
            if len(raw_date) >= 8 and raw_date[:8].isdigit():
                dt = f"{raw_date[:4]}-{raw_date[4:6]}-{raw_date[6:8]}"
            if len(dt) != 10 or dt < MARGIN_START.isoformat() or dt > TODAY.isoformat():
                continue

            try:
                financing_balance = number(bal, "financing_balance")
                financing_buy = number(buy, "financing_buy")
                short_balance = number(short_bal, "short_balance")
                short_volume = number(short_vol, "short_volume", required=False)
                short_sell_volume = number(short_sell, "short_sell_volume", required=False)
                derived_total = total in (None, "")
                total_balance = (
                    financing_balance + short_balance
                    if derived_total
                    else number(total, "total_margin_balance")
                )
                if financing_balance <= 0 or total_balance <= 0:
                    raise ValueError(f"SSE margin balance is not positive on {dt}")
                if abs(total_balance - financing_balance - short_balance) > max(2.0, total_balance * 1e-9):
                    raise ValueError(f"SSE total margin balance does not reconcile on {dt}")
                out.append({
                    "date": dt,
                    "sse_financing_balance_cny": financing_balance,
                    "sse_financing_buy_cny": financing_buy,
                    "sse_short_balance_cny": short_balance,
                    "sse_short_volume": short_volume,
                    "sse_short_sell_volume": short_sell_volume,
                    "sse_total_margin_balance_cny": total_balance,
                    "sse_source_unit": "CNY_and_shares",
                    "sse_source_endpoint": "SSE commonSoaQuery RZRQ_HZ_INFO official margin summary",
                    "sse_total_method": "derived_from_financing_plus_short_balance" if derived_total else "exchange_reported_total",
                })
            except ValueError as exc:
                diagnostics.append({
                    "date": dt,
                    "row_error": str(exc),
                    "row_sample": str(row)[:300],
                })

        diagnostics.append({
            "params": params,
            "rows": len(out),
            "response_keys": list(payload.keys()) if isinstance(payload, dict) else type(payload).__name__,
            "pageHelp": payload.get("pageHelp") if isinstance(payload, dict) else None,
        })
        if out:
            deduped = sorted(
                {row["date"]: row for row in out}.values(),
                key=lambda row: row["date"],
            )
            if len(deduped) != len(out):
                raise ValueError("SSE margin summary returned duplicate trading dates")
            return deduped

    raise ValueError(
        "SSE margin summary returned no parsable historical rows; "
        "probes=" + json.dumps(diagnostics, ensure_ascii=False)[:3000]
    )

def szse_margin_day(day):
    """Fetch SZSE market-wide daily summary and normalize 亿元/亿股 to units.

    The tab-1 summary row is a six-value array, not a dict keyed by display
    labels. Direct named-field responses are also accepted for API variants.
    Unknown or empty responses remain missing observations, never zeros.
    """
    url = "https://www.szse.cn/api/report/ShowReport/data"
    params = {
        "SHOWTYPE": "JSON",
        "CATALOGID": "1837_xxpl",
        "TABKEY": "tab1",
        "txtDate": day,
        "tab1PAGENO": "1",
        "random": str(random.random()),
    }
    payload = None
    endpoint_errors = []
    # Request the market-wide summary explicitly, not per-security tab2 detail.
    for endpoint in (url, "https://www.szse.cn/api/report/ShowReport"):
        try:
            payload = get_szse_json(
                endpoint, params,
                "https://www.szse.cn/disclosure/margin/margin/index.html",
                session=thread_session(),
            )
            break
        except Exception as exc:
            endpoint_errors.append(f"{endpoint}: {exc}")
    if payload is None:
        raise RuntimeError(
            f"All official SZSE market-summary endpoints failed for {day}: "
            + " | ".join(endpoint_errors)
        )

    direct_aliases = {
        "financing_buy": ("jrrzmr", "融资买入额(元)", "融资买入额"),
        "financing_balance": ("jrrzye", "融资余额(元)", "融资余额"),
        "short_sell_volume": ("jrrjmc", "融券卖出量(股/份)", "融券卖出量"),
        "short_volume": ("jrrjyl", "融券余量(股/份)", "融券余量"),
        "short_balance": ("jrrjye", "融券余额(元)", "融券余额"),
        "total_balance": ("jrrzrjye", "融资融券余额(元)", "融资融券余额"),
    }

    def has_direct_fields(obj):
        return isinstance(obj, dict) and all(
            any(alias in obj for alias in aliases)
            for aliases in direct_aliases.values()
        )

    candidates = []
    def add_candidate(obj):
        if isinstance(obj, dict):
            if has_direct_fields(obj):
                candidates.append(("direct_named_fields", obj))
                return
            nested = obj.get("data")
            if isinstance(nested, dict) and has_direct_fields(nested):
                candidates.append(("nested_named_fields", nested))
            elif isinstance(nested, list):
                for item in nested:
                    if isinstance(item, dict):
                        if has_direct_fields(item):
                            candidates.append(("block_row_named_fields", item))
                        elif isinstance(item.get("data"), list):
                            candidates.append(("block_row_data_array", item["data"]))
                    elif isinstance(item, list):
                        candidates.append(("block_row_array", item))
                if len(nested) >= 6 and not candidates and all(
                    not isinstance(v, (dict, list)) for v in nested[:6]
                ):
                    candidates.append(("block_data_array", nested))
        elif isinstance(obj, list):
            if len(obj) >= 6 and all(not isinstance(v, (dict, list)) for v in obj[:6]):
                candidates.append(("direct_six_value_array", obj))
            else:
                for item in obj:
                    add_candidate(item)

    add_candidate(payload)
    if not candidates:
        raise ValueError(
            f"SZSE margin response has no recognized summary row for {day}; "
            f"type={type(payload).__name__}; keys="
            f"{list(payload.keys()) if isinstance(payload, dict) else 'n/a'}"
        )

    aliases_order = [
        "financing_buy", "financing_balance", "short_sell_volume",
        "short_volume", "short_balance", "total_balance",
    ]

    def clean_number(value, label):
        if value is None:
            raise ValueError(f"SZSE margin missing {label} on {day}")
        raw = str(value).replace(",", "").replace("&nbsp;", "").strip()
        raw = raw.replace("亿元", "").replace("亿股", "").replace("亿份", "")
        if raw in ("", "-", "--", "—", "N/A", "null", "None"):
            raise ValueError(f"SZSE margin blank {label} on {day}: {raw!r}")
        try:
            number = float(raw)
        except ValueError:
            raise ValueError(f"SZSE margin non-numeric {label} on {day}: {raw!r}")
        if not (number >= 0 and number < 1e7):
            raise ValueError(f"SZSE margin implausible {label} on {day}: {number}")
        return number

    parsed = None
    last_error = "no six-column row"
    for shape, row in candidates:
        try:
            if isinstance(row, dict):
                values = [
                    next(row[key] for key in direct_aliases[field] if key in row)
                    for field in aliases_order
                ]
                source_date = next(
                    (row[key] for key in ("date", "trade_date", "jyrq", "信用交易日期") if row.get(key)),
                    None,
                )
            else:
                values = list(row[:6])
                source_date = None
            if len(values) < 6:
                continue
            nums = [clean_number(value, field) for value, field in zip(values, aliases_order)]
            if source_date:
                source_day = str(source_date).replace("-", "")[:8]
                if source_day.isdigit() and source_day != day.replace("-", ""):
                    raise ValueError(f"SZSE response date mismatch: requested {day}, got {source_date}")
            fin_buy, fin_balance, short_sell, short_volume, short_balance, total_balance = nums
            # A present source row with all-zero balances is an observed zero,
            # not a missing observation (e.g. at the beginning of the margin-trading series).
            if fin_balance < 0 or total_balance < 0 or total_balance + 1e-9 < fin_balance:
                raise ValueError(
                    f"SZSE summary balances are implausible on {day}: "
                    f"financing={fin_balance}, total={total_balance}"
                )
            scale = 100_000_000
            parsed = {
                "date": day,
                "szse_financing_buy_cny": fin_buy * scale,
                "szse_financing_balance_cny": fin_balance * scale,
                "szse_short_sell_volume": short_sell * scale,
                "szse_short_volume": short_volume * scale,
                "szse_short_balance_cny": short_balance * scale,
                "szse_total_margin_balance_cny": total_balance * scale,
                "szse_source_unit": "100m_CNY_and_100m_shares",
                "szse_source_endpoint": "SZSE 1837_xxpl tab1 market-wide daily summary",
                "szse_response_shape": shape,
            }
            tolerance = 0.02 * scale
            if abs(
                parsed["szse_total_margin_balance_cny"]
                - parsed["szse_financing_balance_cny"]
                - parsed["szse_short_balance_cny"]
            ) > tolerance:
                raise ValueError(
                    f"SZSE total does not reconcile to financing + short balance on {day}"
                )
            break
        except (ValueError, StopIteration) as exc:
            parsed = None
            last_error = str(exc)

    if parsed is None:
        raise ValueError(
            f"SZSE margin response could not be normalized for {day}; "
            f"candidate_shapes={[item[0] for item in candidates]}; last_error={last_error}"
        )
    return parsed

def collect_margin():
    sse = sse_margin()
    if not sse:
        raise ValueError("SSE margin endpoint returned an empty historical series")
    write("sse-margin-daily.json", {
        "schema_version": "1.0",
        "source": "SSE commonSoaQuery RZRQ_HZ_INFO official margin summary",
        "source_unit": "CNY_and_shares",
        "data_tier": "official_exchange",
        "is_official": True,
        "strategy_eligible": False,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "row_count": len(sse),
        "start": sse[0]["date"],
        "end": sse[-1]["date"],
        "rows": sse,
    })

    old_path = OUT / "official-margin-daily.json"
    progress_path = OUT / "official-margin-progress.json"
    old = json.loads(old_path.read_text(encoding="utf-8")) if old_path.exists() else {"rows": []}
    progress = json.loads(progress_path.read_text(encoding="utf-8")) if progress_path.exists() else {"rows": []}

    old_rows = {x["date"]: x for x in old.get("rows", []) if x.get("date")}
    for row in progress.get("rows", []):
        if row.get("date"):
            old_rows[row["date"]] = row

    latest = max(old_rows) if old_rows else None
    cutoff = (
        (date.fromisoformat(latest) - timedelta(days=10)).isoformat()
        if latest else MARGIN_START.isoformat()
    )
    # Keep the last successful observation while attempting to refresh the tail.
    # If the exchange endpoint is unreachable, an older verified row is better
    # than deleting it and turning a transient outage into a permanent gap.
    out = dict(old_rows)
    todo = [
        row for row in sse
        if row["date"] not in old_rows or row["date"] >= cutoff
    ]
    failures = []
    newly_collected = {}

    def collect_one(row):
        try:
            szse = szse_margin_day(row["date"])
            merged = {
                **row,
                **szse,
                "market_financing_balance_cny": (
                    row["sse_financing_balance_cny"] + szse["szse_financing_balance_cny"]
                ),
                "market_total_margin_balance_cny": (
                    row["sse_total_margin_balance_cny"] + szse["szse_total_margin_balance_cny"]
                ),
            }
            return merged, None
        except Exception as exc:
            return None, {"date": row["date"], "error": str(exc)}

    processed = 0
    batch_size = 16
    network_blocked = False
    for batch_start in range(0, len(todo), batch_size):
        batch = todo[batch_start:batch_start + batch_size]
        batch_errors = []
        with ThreadPoolExecutor(max_workers=16) as pool:
            futures = [pool.submit(collect_one, row) for row in batch]
            for future in as_completed(futures):
                merged, error = future.result()
                if merged is not None:
                    newly_collected[merged["date"]] = merged
                if error is not None:
                    failures.append(error)
                    batch_errors.append(error)
                processed += 1

        # The CI runner can lose all egress to www.szse.cn. In that case,
        # stop after one small batch rather than retrying thousands of dates
        # that cannot be reached. Failed dates remain missing and pending.
        network_failures = sum(
            "network is unreachable" in str(item.get("error", "")).lower()
            or "errno 101" in str(item.get("error", "")).lower()
            for item in batch_errors
        )
        network_blocked = network_failures >= 6
        checkpoint_rows = {**out, **newly_collected}
        pending_count = max(0, len(todo) - processed)
        write("official-margin-progress.json", {
            "schema_version": "1.1",
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "source": "SSE confirmed trading calendar + SZSE 1837_xxpl tab1 daily query",
            "status": "PAUSED_NETWORK_BLOCKED" if network_blocked else "PARTIAL_CHECKPOINT",
            "sse_rows": len(sse),
            "processed_in_this_run": processed,
            "pending_dates": pending_count,
            "network_blocked": network_blocked,
            "network_failures_in_last_batch": network_failures,
            "rows": sorted(checkpoint_rows.values(), key=lambda item: item["date"]),
            "failures": failures,
        })
        print(
            f"SZSE margin checkpoint: {processed}/{len(todo)} dates; "
            f"matched={len(checkpoint_rows)}; gaps={len(failures)}; "
            f"network_blocked={network_blocked}; pending={pending_count}",
            flush=True,
        )
        if network_blocked:
            break

    all_rows = {**out, **newly_collected}
    rows = sorted(all_rows.values(), key=lambda item: item["date"])
    if not failures and len(rows) == len(sse) and progress_path.exists():
        progress_path.unlink()

    return {
        "rows": rows,
        "sse_rows": len(sse),
        "matched_rows": len(rows),
        "failures": failures,
        "unmatched_dates": [item["date"] for item in failures],
        "network_blocked": network_blocked,
        "pending_dates": max(0, len(todo) - processed),
        "start": rows[0]["date"] if rows else None,
        "end": rows[-1]["date"] if rows else None,
        "checkpoint_file": (
            "data/contrarian/official-margin-progress.json" if progress_path.exists() else None
        ),
    }

def sse_etf_day(day):
    url="https://query.sse.com.cn/commonQuery.do"
    p={"isPagination":"false","pageHelp.pageSize":"10000","pageHelp.pageNo":"1",
      "pageHelp.beginPage":"1","pageHelp.cacheSize":"1","pageHelp.endPage":"1",
      "sqlId":"COMMON_SSE_ZQPZ_ETFZL_XXPL_ETFGM_SEARCH_L","STAT_DATE":day}
    d=get_json(url,p,"https://www.sse.com.cn/market/funddata/volumn/etfvolumn/",session=thread_session())
    out=[]
    if d is None: return out
    if not isinstance(d,dict): raise ValueError(f"Unexpected SSE ETF response type: {type(d).__name__}")
    data_rows=d.get("result")
    if not isinstance(data_rows,list) or not data_rows:
        data_rows=(d.get("pageHelp") or {}).get("data") or []
    if not isinstance(data_rows,list):
        data_rows=[]
    for x in data_rows:
        code=str(x.get("SEC_CODE","")).strip()
        vol=x.get("TOT_VOL")
        if code in ETF_CODES and vol not in (None,"","-"):
            out.append({"date":day,"code":code,"name":str(x.get("SEC_NAME","")),
              "shares":float(vol)*10000,"exchange":"SSE","unit":"shares",
              "source_unit":"10k_shares","source_endpoint":"SSE COMMON_SSE_ZQPZ_ETFZL_XXPL_ETFGM_SEARCH_L"})
    return out

def szse_etf_window(start,end):
    # SZSE endpoint: max ~180-day range, 20 rows/page, tab1PAGENO pagination.
    url="https://www.szse.cn/api/report/ShowReport/data"
    code="159915"
    out=[]
    headers={"Referer":"https://www.szse.cn/market/fund/volume/etf/index.html",
             "Accept":"application/json, text/javascript, */*; q=0.01",
             "X-Requested-With":"XMLHttpRequest"}
    page=1
    while True:
        p={"SHOWTYPE":"JSON","CATALOGID":"scsj_fund_jjgm","TABKEY":"tab1",
           "jjlb":"ETF","txtDm":code,"txtStart":start,"txtEnd":end,
           "tab1PAGENO":str(page),"random":str(random.random())}
        last=None
        for attempt in range(6):
            try:
                r=S.get(url,params=p,headers=headers,timeout=90,verify=True)
                r.raise_for_status()
                payload=r.json()
                break
            except Exception as exc:
                last=exc
                message=str(exc).lower()
                if "network is unreachable" in message or "errno 101" in message:
                    raise RuntimeError("SZSE ETF network unavailable; use previously validated archive: "+str(last))
                if attempt==5: raise RuntimeError("SZSE ETF "+code+" "+start+".."+end+" page "+str(page)+" failed: "+str(last))
                time.sleep(min(30,2**attempt)+random.random())
        blocks=payload if isinstance(payload,list) else [payload]
        block=blocks[0] if blocks else {}
        if not isinstance(block,dict):
            raise ValueError("SZSE ETF unexpected response block: "+type(block).__name__)
        if block.get("error"):
            raise ValueError("SZSE ETF API error "+start+".."+end+" page "+str(page)+": "+str(block.get("error")))
        items=block.get("data") or []
        for item in items:
            if not isinstance(item,dict): continue
            dt=str(item.get("size_date",""))[:10]
            c0=str(item.get("fund_code",code)).split(".")[0].zfill(6)
            raw=item.get("current_size")
            if c0!=code or not dt or raw in (None,"","-"): continue
            val=float(str(raw).replace(",","").strip())
            out.append({"date":dt,"code":c0,
                "name":str(item.get("security_short_name","")),
                "shares":val*10000,"exchange":"SZSE","unit":"shares",
                "source_unit":"10k_shares","source_endpoint":"SZSE scsj_fund_jjgm"})
        meta=block.get("metadata") or {}
        try: pagecount=int(meta.get("pagecount",1) or 1)
        except (TypeError,ValueError): pagecount=1
        if page>=pagecount or not items: break
        page+=1
        time.sleep(.55+random.random()*.4)
    return out

def collect_etf():
    old_path=OUT/"official-etf-shares-daily.json"
    old=json.loads(old_path.read_text(encoding="utf-8")) if old_path.exists() else {"rows":[]}
    old_rows={(x["date"],x["code"]):x for x in old.get("rows",[])}
    old_sse=[{**x,"source_unit":x.get("source_unit","10k_shares"),
      "source_endpoint":x.get("source_endpoint","SSE COMMON_SSE_ZQPZ_ETFZL_XXPL_ETFGM_SEARCH_L")}
      for x in old_rows.values() if x.get("exchange")=="SSE"]

    # Use 510050's observed trading dates as the exchange calendar. Query only
    # missing ETF/date pairs plus the recent tail, rather than replaying 2012-now.
    calendar=sorted({x["date"] for x in old_sse if x.get("code")=="510050"})
    if not calendar:
        calendar=sorted({x["date"] for x in old_sse})
    existing={(x["date"],x["code"]) for x in old_sse}
    missing_days=set()
    for day in calendar:
        for code in ETF_SSE_CODES:
            if day>=ETF_OFFICIAL_STARTS[code] and (day,code) not in existing:
                missing_days.add(day)

    latest=max((x["date"] for x in old_sse),default=None)
    tail_start=(date.fromisoformat(latest)-timedelta(days=10)) if latest else min(
        date.fromisoformat(ETF_OFFICIAL_STARTS[c]) for c in ETF_SSE_CODES)
    tail_start=max(tail_start,TODAY-timedelta(days=10))
    d=tail_start
    while d<=TODAY:
        if d.weekday()<5:
            day=d.isoformat()
            if any(day>=ETF_OFFICIAL_STARTS[c] and (day,c) not in existing for c in ETF_SSE_CODES):
                missing_days.add(day)
        d+=timedelta(days=1)

    new_sse=[]; sse_failures=[]
    def fetch_sse_day(day):
        try:
            return sse_etf_day(day),None
        except Exception as exc:
            return [],{"date":day,"error":str(exc)}
    ordered_days=sorted(missing_days)
    with ThreadPoolExecutor(max_workers=6) as pool:
        futures=[pool.submit(fetch_sse_day,day) for day in ordered_days]
        for i,future in enumerate(as_completed(futures),1):
            rows,error=future.result()
            new_sse.extend(rows)
            if error: sse_failures.append(error)
            if i%200==0:
                print(f"SSE ETF missing dates processed: {i}/{len(ordered_days)}; new_rows={len(new_sse)}; errors={len(sse_failures)}",flush=True)

    sse_map={(x["date"],x["code"]):x for x in old_sse}
    for x in new_sse:
        sse_map[(x["date"],x["code"])]=x
    sse_rows=list(sse_map.values())

    # Preserve the full last-validated SZSE archive when the exchange host is
    # unreachable. Never truncate the existing tail before a replacement fetch
    # succeeds; the QA workflow separately checks the cached archive.
    existing_sz=[x for x in old_rows.values() if x.get("exchange")=="SZSE"]
    latest_sz=max((x["date"] for x in existing_sz),default=None)
    cutoff_sz=(date.fromisoformat(latest_sz)-timedelta(days=10)) if latest_sz else SZSE_ETF_START
    szse_refresh_status="NOT_ATTEMPTED"
    szse_refresh_error=None
    sz_new=[]
    try:
        d=max(SZSE_ETF_START,cutoff_sz)
        while d<=TODAY:
            e=min(TODAY,d+timedelta(days=179))
            sz_new.extend(szse_etf_window(d.isoformat(),e.isoformat()))
            d=e+timedelta(days=1)
            time.sleep(.2)
        sz_rows=[x for x in existing_sz if x["date"]<cutoff_sz.isoformat()] + sz_new
        szse_refresh_status="REFRESHED"
    except Exception as exc:
        if not existing_sz:
            raise
        sz_rows=existing_sz
        szse_refresh_status="CACHED_PREVIOUS_OFFICIAL_ARCHIVE_NETWORK_OR_SOURCE_ERROR"
        szse_refresh_error=str(exc)

    dedup={(x["date"],x["code"]):x for x in sse_rows+sz_rows}
    rows=sorted(dedup.values(),key=lambda x:(x["date"],x["code"]))
    if not rows:
        raise ValueError("No ETF share observations returned")
    return {"rows":rows,"count":len(rows),"codes":sorted({x["code"] for x in rows}),
      "start":rows[0]["date"],"end":rows[-1]["date"],
      "listing_dates":ETF_LISTING_DATES,"official_data_available_from":ETF_OFFICIAL_STARTS,
      "collection":{"sse_trading_calendar_days":len(calendar),"sse_missing_days_queried":len(ordered_days),
        "sse_new_rows":len(new_sse),"sse_failed_days":sse_failures,
        "szse_refresh_status":szse_refresh_status,"szse_refresh_error":szse_refresh_error,
        "szse_cached_rows_reused":len(existing_sz),"szse_new_rows":len(sz_new)},
      "history_limits":{"159915":"Current committed official observation history begins 2016-12-08. SZSE endpoint is a rolling-history source; 2016-08-03 to 2016-12-07 and pre-2016-08 estimates are not included in the official series."}}

def write(name,payload):
    b=(json.dumps(payload,ensure_ascii=False,indent=2,allow_nan=False)+"\n").encode()
    p=OUT/name;p.write_bytes(b);return {"file":str(p.relative_to(ROOT)),"sha256":sha(b),"bytes":len(b)}

def main():
    status={"schema_version":"1.0","generated_at":datetime.now(timezone.utc).isoformat(),
      "sources":{"margin":"SSE queryMargin.do official date-range summary + SZSE 1837_xxpl tab1 market-wide report",
      "etf":"SSE historical STAT_DATE endpoint + SZSE official scsj_fund_jjgm JSON report",
      "rights":"Official exchange public endpoints; source attribution retained; verify applicable website/API terms before external redistribution"}}
    try:
        m=collect_margin()
        status["margin"]={"status":"SUCCESS" if not m["failures"] else ("PARTIAL_NETWORK_BLOCKED" if m.get("network_blocked") else "PARTIAL_WITH_DATE_GAPS"),
          "rows":m["matched_rows"],"sse_rows":m["sse_rows"],"start":m["start"],"end":m["end"],
          "failed_dates":len(m["failures"]),"pending_dates":m.get("pending_dates"),
          "network_blocked":m.get("network_blocked",False)}
        status["margin_file"]=write("official-margin-daily.json",{"source":status["sources"]["margin"],**m})
    except Exception as e: status["margin"]={"status":"FAILED","error":str(e)}
    try:
        e=collect_etf()
        status["etf"]={"status":"SUCCESS","rows":e["count"],"codes":e["codes"],"start":e["start"],"end":e["end"],
          "szse_refresh_status":(e.get("collection") or {}).get("szse_refresh_status"),
          "szse_cached_rows_reused":(e.get("collection") or {}).get("szse_cached_rows_reused"),
          "szse_refresh_error":(e.get("collection") or {}).get("szse_refresh_error")}
        status["etf_file"]=write("official-etf-shares-daily.json",{"source":status["sources"]["etf"],**e})
    except Exception as e: status["etf"]={"status":"FAILED","error":str(e)}
    write("official-exchange-status.json",status)
    print(json.dumps(status,ensure_ascii=False,indent=2))
    if status["margin"]["status"] not in ("SUCCESS","PARTIAL_WITH_DATE_GAPS","PARTIAL_NETWORK_BLOCKED") or status["etf"]["status"]!="SUCCESS":
        raise SystemExit(1)

if __name__=="__main__": main()
