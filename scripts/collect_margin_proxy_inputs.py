#!/usr/bin/env python3
"""Fast pre-stage for SSE official margin history and separately labelled SZSE proxy estimates."""
import json
from datetime import datetime, timezone

from collect_official_exchange_data import OUT, sse_margin, write
from collect_free_crosschecks import eastmoney_margin, save, build_margin_proxy


def main():
    sse_rows = sse_margin()
    if not sse_rows or len(sse_rows) < 3000 or sse_rows[0]["date"] != "2010-03-31":
        raise SystemExit("SSE official history failed minimum coverage gate")

    sse_meta = write("sse-margin-daily.json", {
        "schema_version": "1.0",
        "source": "SSE commonSoaQuery RZRQ_HZ_INFO official margin summary",
        "source_unit": "CNY_and_shares",
        "data_tier": "official_exchange",
        "is_official": True,
        "strategy_eligible": False,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "row_count": len(sse_rows),
        "start": sse_rows[0]["date"],
        "end": sse_rows[-1]["date"],
        "rows": sse_rows,
    })

    east = eastmoney_margin()
    save("eastmoney-margin-crosscheck.json", east)
    proxy = build_margin_proxy(east)
    proxy_sha = save("market-margin-estimated-proxy.json", proxy)
    audit = {k: v for k, v in proxy.items() if k != "rows"}
    audit["proxy_file_sha256"] = proxy_sha
    audit["sse_file_sha256"] = sse_meta["sha256"]
    audit_sha = save("market-margin-estimated-proxy-audit.json", audit)

    summary = {
        "sse_official": {
            "rows": len(sse_rows),
            "start": sse_rows[0]["date"],
            "end": sse_rows[-1]["date"],
            "sha256": sse_meta["sha256"],
        },
        "eastmoney": {
            "status": east.get("status"),
            "rows": east.get("row_count"),
            "first": east.get("first_date"),
            "last": east.get("last_date"),
            "raw_payload_sha256": east.get("raw_payload_sha256"),
        },
        "margin_proxy": {
            "status": proxy.get("status"),
            "rows": proxy.get("row_count"),
            "first": proxy.get("first_date"),
            "last": proxy.get("last_date"),
            "reconciled_rows": proxy.get("component_reconciled_rows"),
            "flagged_rows": proxy.get("flagged_rows"),
            "sha256": proxy_sha,
            "audit_sha256": audit_sha,
        },
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    if east.get("status") != "SUCCESS" or proxy.get("status") != "SUCCESS":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
