#!/usr/bin/env python3
"""순현금 계정 점검 (수동): 새 규칙으로 회사별 현금성자산·차입금 항목·순현금(연결/별도) 출력 (회사 공개 재무만)"""
import os, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import collect as C  # noqa: E402
T = 1e12
def show(tag, f):
    cash = (f.get("cash") or 0) + (f.get("st_fin") or 0)
    print(f"   [{tag}] 현금 {(f.get('cash') or 0)/T:.3f} + 단기금융 {(f.get('st_fin') or 0)/T:.3f} = {cash/T:.3f} | 차입 {(f.get('borrowings') or 0)/T:.3f}{' (금융부채 대체)' if f.get('borrow_alt') else ''} | 순현금 {(cash-(f.get('borrowings') or 0))/T:+.3f} | 기타금융자산 {(f.get('other_fin') or 0)/T:.3f} | 리스 {(f.get('lease') or 0)/T:.3f} | 부채 {(f.get('liabilities') or 0)/T:.3f}")
    for n, v in f.get("borrow_items") or []:
        print(f"        - {n}: {v/T:.3f}")
if os.environ.get("FP_RAW"):
    for cc in os.environ["FP_CORPS"].split(","):
        j = C.dart_get("fnlttSinglAcntAll.json", corp_code=cc, bsns_year="2026", reprt_code="11014", fs_div="CFS")
        for r in j.get("list") or []:
            if r.get("sj_div") == "BS" and ("Deposit" in (r.get("account_id") or "") or "금융" in (r.get("account_nm") or "") or "예금" in (r.get("account_nm") or "")):
                print("   RAW", r.get("account_id"), r.get("account_nm"), r.get("thstrm_amount"))
    sys.exit(0)
for cc in os.environ["FP_CORPS"].split(","):
    f = C.fetch_latest_fin(cc)
    print(f"=== {cc} {f.get('period')} {f.get('fs')} rcept={f.get('rcept_no')}" if f else f"=== {cc} 없음")
    if f:
        show(f.get("fs"), f)
        if f.get("sep"):
            show("별도", f["sep"])
