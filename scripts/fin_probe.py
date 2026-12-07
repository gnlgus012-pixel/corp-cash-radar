#!/usr/bin/env python3
"""재무 항목 확인 (수동): 회사·보고서별 부채총계·자본총계 등 주요 계정 출력 (회사 공개 재무만)"""
import os, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import collect as C  # noqa: E402
cc, y, rc = os.environ["FP_CORP"], os.environ.get("FP_YEAR", "2026"), os.environ.get("FP_REPRT", "11014")
for fs in ("CFS", "OFS"):
    j = C.dart_get("fnlttSinglAcntAll.json", corp_code=cc, bsns_year=y, reprt_code=rc, fs_div=fs)
    print(f"== {fs} status={j.get('status')} {j.get('message','')}")
    for r in j.get("list") or []:
        if r.get("sj_div") == "BS" and r.get("account_nm", "").replace(" ", "") in ("부채총계", "자본총계", "자산총계", "지배기업의소유주에게귀속되는자본", "지배기업소유주지분"):
            print("  ", r["account_nm"], "| 당기", r.get("thstrm_amount"), "| 전기말", r.get("frmtrm_amount"), "|", r.get("rcept_no"))
