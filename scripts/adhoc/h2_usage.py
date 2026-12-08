#!/usr/bin/env python3
"""
하반기(2026.7~12) 자금조달 법인의 '공모·사모자금 사용내역' 받기 — 타겟리스트용 일회성 수집
  DART 정기보고서 주요정보 API
    pssrpCptalUseDtls.json  공모자금의 사용내역
    prvsrpCptalUseDtls.json 사모자금의 사용내역
  기준 보고서: 2026년 3분기보고서(11014). 없으면 반기보고서(11012)도 받아 둔다.
결과 JSON 경로를 인자로 받는다 (워크플로에서 암호화해서만 내보냄).
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import collect as C  # noqa: E402

CATS = ("유상증자", "메자닌 발행", "회사채 발행", "IPO 공모", "신종자본증권 발행")


def pay(e):
    return dict((e.get("detail") or {}).get("dates") or []).get("납입일")


def main():
    out = Path(sys.argv[1])
    data = json.loads(C.OUT_PATH.read_text(encoding="utf-8"))
    corps = {}
    for e in data["events"]:
        d = e.get("detail") or {}
        if e["category"] not in CATS or e.get("type") != "유입" or d.get("old") or d.get("dup"):
            continue
        p = pay(e)
        if (p and "2026-07-01" <= p <= "2026-12-31") or (not p and e["date"] >= "20260701"):
            corps[e["corp_code"]] = e["corp_name"]
    res = {}
    n = 0
    for cc in corps:
        r = {}
        for rc in ("11014", "11012"):
            got = {}
            for key, ep in (("pub", "pssrpCptalUseDtls.json"), ("prv", "prvsrpCptalUseDtls.json")):
                try:
                    j = C.dart_get(ep, corp_code=cc, bsns_year="2026", reprt_code=rc)
                except C.DartError as ex:
                    j = {"status": "ERR", "message": str(ex)[:80]}
                n += 1
                got[key] = j.get("list") or []
                got[key + "_st"] = j.get("status")
            r[rc] = got
            if rc == "11014" and (got["pub_st"] in ("000", "013") or got["prv_st"] in ("000", "013")) and (got["pub"] or got["prv"]):
                break   # 3분기 자료가 있으면 반기는 생략
        res[cc] = r
    out.write_text(json.dumps(res, ensure_ascii=False), encoding="utf-8")
    st = {}
    for r in res.values():
        k = "3Q있음" if (r["11014"]["pub"] or r["11014"]["prv"]) else ("반기만" if "11012" in r and (r["11012"]["pub"] or r["11012"]["prv"]) else "없음")
        st[k] = st.get(k, 0) + 1
    C.log(f"법인 {len(corps)} · 호출 {n} · {st}")


if __name__ == "__main__":
    main()
