#!/usr/bin/env python3
"""점검용(일회성): 차입금 0·금융업 오분류 의심 법인의 재무상태표 부채 계정 원문 (회사 공개 재무만)"""
import json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import collect as C  # noqa: E402
d = json.loads(C.OUT_PATH.read_text(encoding="utf-8"))
z = [c for c in d["companies"] if c.get("fin") and not c.get("financial") and not c["fin"].get("borrowings") and (c["fin"].get("liabilities") or 0) >= 1.2e11]
nf = [c for c in d["companies"] if c.get("financial") and not str((c.get("info") or {}).get("induty_code", "")).startswith(("64", "65", "66"))]
odd = [c for c in d["companies"] if any(x["code"] in ("no_assets", "borrow_gt_liab") for x in c.get("flags", []))]
for tag, xs in (("ZERO", z), ("FIN", nf), ("ODD", odd)):
    for c in xs:
        fs = "CFS" if c["fin"]["fs"] == "연결" else "OFS"
        j = C.dart_get("fnlttSinglAcntAll.json", corp_code=c["corp_code"], bsns_year="2026", reprt_code="11014", fs_div=fs)
        print(f"@@{tag}|{c['name']}|{c['corp_code']}|{(c['fin'].get('assets') or 0)/1e8:.0f}", flush=True)
        for r in j.get("list") or []:
            if r.get("sj_div") == "BS" and C.to_int(r.get("thstrm_amount")):
                print(f"  {r.get('account_id')}|{r.get('account_nm')}|{C.to_int(r['thstrm_amount'])/1e8:.0f}")
for a, b in (("20261101", "20261130"), ("20261201", "20261222")):
    j = C.dart_get("list.json", bgn_de=a, end_de=b, pblntf_ty="A", last_reprt_at="Y", page_no=1, page_count=100)
    print("@@LIST", a, b, j.get("total_count"), j.get("total_page"))
