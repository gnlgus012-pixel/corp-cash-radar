#!/usr/bin/env python3
"""하반기 회사채·IPO·공모증자 이벤트의 증권신고서 '자금의 사용목적' 받기 (일회성, 결과는 암호화)"""
import json
import sys
from datetime import timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import collect as C  # noqa: E402

CATS = ("유상증자", "메자닌 발행", "회사채 발행", "IPO 공모", "신종자본증권 발행")


def pay(e):
    return dict((e.get("detail") or {}).get("dates") or []).get("납입일")


def main():
    out = Path(sys.argv[1])
    data = json.loads(C.OUT_PATH.read_text(encoding="utf-8"))
    res = {}
    today = C.now_kst().date()
    want = {}   # (corp, endpoint) -> [rcept_no...], 기간
    for e in data["events"]:
        d = e.get("detail") or {}
        if e["category"] not in CATS or e.get("type") != "유입" or d.get("old") or d.get("dup") or d.get("uses"):
            continue
        p = pay(e)
        if not ((p and "2026-07-01" <= p <= "2026-12-31") or (not p and e["date"] >= "20260701")):
            continue
        ep = "bdRs.json" if e["category"] in ("회사채 발행", "신종자본증권 발행", "메자닌 발행") else "estkRs.json"
        w = want.setdefault((e["corp_code"], ep), {"rns": [], "d": []})
        w["rns"].append(e["rcept_no"]); w["d"].append(C.parse_ymd(e["date"]))
    C.log(f"법인·종류 {len(want)}건 조회")
    import os, time
    lim = int(os.environ.get("H2_LIMIT", "0") or 0)
    for n, ((cc, ep), w) in enumerate(want.items()):
        if lim and n >= lim:
            break
        t0 = time.monotonic()
        bgn = min(w["d"]) - timedelta(days=150)
        end = min(today, max(w["d"]) + timedelta(days=30))
        try:
            j = C.dart_get(ep, corp_code=cc, bgn_de=C.ymd(bgn), end_de=C.ymd(end))
        except C.DartError as ex:
            j = {"status": "ERR", "message": str(ex)[:80]}
        print(f"{n} {ep} st={j.get('status')} {time.monotonic() - t0:.1f}s days={(end - bgn).days}", flush=True)
        groups = [g for g in j.get("group") or [] if "사용" in (g.get("title") or "") or "목적" in (g.get("title") or "")]
        res[cc + "|" + ep] = {"rns": w["rns"], "st": j.get("status"), "titles": [g.get("title") for g in j.get("group") or []], "groups": groups}
    out.write_text(json.dumps(res, ensure_ascii=False), encoding="utf-8")
    C.log(f"조회 {len(res)} · 사용목적 있음 {sum(1 for v in res.values() if v['groups'])}")


if __name__ == "__main__":
    main()
