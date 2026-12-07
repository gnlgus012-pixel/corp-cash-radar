#!/usr/bin/env python3
"""순현금 계정 점검 (수동, 임시): 회사별 연결 재무상태표에서 현금·금융자산·차입·사채·리스 관련 행 출력 (회사 공개 재무만)"""
import os, re, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import collect as C  # noqa: E402
KW = re.compile(r"현금|금융상품|금융자산|투자자산|예치|차입|사채|리스부채|유동성|금융부채|부채총계|자산총계|자본총계")
for cc in os.environ["FP_CORPS"].split(","):
    for fs in ("CFS",):
        j = C.dart_get("fnlttSinglAcntAll.json", corp_code=cc, bsns_year="2026", reprt_code="11014", fs_div=fs)
        L = j.get("list") or []
        print(f"=== {cc} {fs} status={j.get('status')} rows={len(L)} rcept={L[0].get('rcept_no') if L else ''}")
        for r in L:
            if r.get("sj_div") == "BS" and KW.search(r.get("account_nm", "")):
                print(f"   {r.get('account_id','')[:45]:45} | {r.get('account_nm','')[:40]:40} | {r.get('thstrm_amount','')}")
