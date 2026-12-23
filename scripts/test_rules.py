#!/usr/bin/env python3
"""계산 규칙 자동 점검 — 갱신 전에 돌려서, 고친 오류가 되살아나면 바로 알 수 있게 (외부 접속 없음)"""
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import alert as A  # noqa: E402
import collect as C  # noqa: E402
import dedupe as X  # noqa: E402
import holders as H  # noqa: E402
import pledge as P  # noqa: E402

N = [0]


def ev(day, nm, amt, pay=None, ff=None, cat="유상증자", mat=None, corp="1"):
    N[0] += 1
    d = {"amount": amt, "dates": ([["납입일", pay]] if pay else []) + ([["만기일", mat]] if mat else [])}
    if ff:
        d["first_filed"] = ff
    return {"rcept_no": f"{day}{N[0]:06d}", "date": day, "report_nm": nm, "category": cat, "corp_code": corp,
            "correction": "정정" in nm, "detail": d}


def alive(*evs):
    X.mark_duplicates(list(evs))
    return [i for i, e in enumerate(evs) if not e["detail"].get("dup")]


def bs(*rows):
    return C.parse_financials([{"sj_div": "BS", "account_id": a, "account_nm": n, "thstrm_amount": str(v)} for a, n, v in rows])


U, S = "주요사항보고서(유상증자결정)", "증권신고서(지분증권)"
# 정정 공시: 금액·납입일이 바뀌어도 최신 한 건만
assert alive(ev("20261030", U, 14809, "2026-11-06"), ev("20261103", "[기재정정]" + U, 13412, "2026-11-06", "2026-10-30")) == [1]
assert alive(ev("20261016", U, 100, "2026-12-01"), ev("20261208", "[기재정정]" + U, 100, "2027-01-15", "2026-10-15")) == [1]
# 같은 날 두 회차의 정정은 각자 짝을 찾음
assert alive(ev("20260824", U, 675, "2026-09-01"), ev("20260824", U, 325, "2026-09-04"),
             ev("20260901", "[기재정정]" + U, 375, "2026-09-01", "2026-08-24"), ev("20260901", "[기재정정]" + U, 625, "2026-09-04", "2026-08-24")) == [2, 3]
# 금액만 같은 별개 거래는 둘 다 남김
assert alive(ev("20260326", U, 1000, "2026-03-30"), ev("20260928", U, 1000, "2026-09-30")) == [0, 1]
# IPO 는 [기재정정]→[발행조건확정] 이 앞 신고서를 대체, 회사채는 납입일이 다르면 다른 회차
assert alive(ev("20261026", S, 213, "2026-11-27"), ev("20261113", "[기재정정]" + S, 213, "2026-12-17"), ev("20261211", "[발행조건확정]" + S, 213, "2026-12-17")) == [2]
B_ = "증권신고서(채무증권)"
assert alive(ev("20260728", "[발행조건확정]" + B_, 5000, "2026-07-28"), ev("20260914", "[발행조건확정]" + B_, 400, "2026-09-15")) == [0, 1]
# 영구 CB 는 메자닌 쪽 한 건
assert alive(ev("20261113", "주요사항보고서(전환사채권발행결정)", 3000, "2026-11-12", cat="메자닌 발행"),
             ev("20261113", "주요사항보고서(자본으로인정되는채무증권발행결정)", 3000, "2026-11-12", cat="신종자본증권 발행")) == [0]
# 차입금: 소계 중복·이자부차입금·금융부채 대체
b = ("ifrs-full_Assets", "자산총계", 1000), ("ifrs-full_Liabilities", "부채총계", 600)
assert bs(*b, ("ifrs-full_LongtermBorrowings", "장기차입금및사채", 300), ("-", "장기차입금", 200), ("-", "장기사채", 100))["borrowings"] == 300
assert bs(*b, ("ifrs-full_CurrentBorrowings", "유동성이자부차입금", 70))["borrowings"] == 70
f = bs(*b, ("ifrs-full_OtherCurrentFinancialLiabilities", "기타 유동 금융부채", 200))
assert f["borrowings"] == 200 and f["borrow_alt"]
assert bs(*b, ("ifrs-full_OtherCurrentFinancialLiabilities", "기타 유동 금융부채", 50))["borrowings"] == 0
# 금융업 판정: 비중이 작은 일반 회사는 제외하지 않음
assert not C.is_financial({"fin_share": 0.11}, "63120") and C.is_financial({"fin_share": 0.05}, "66121") and C.is_financial({"fin_share": 0.43}, "20494")
# 재무 기준: 새해 1월에도 3분기 보고서는 최신
assert C.due_period(date(2027, 1, 4)) == 20263 and C.due_period(date(2027, 4, 10)) == 20264 and C.period_ord("2026 3분기") == 20263
# 담보
assert P.lender_kind("iM뱅크") == "은행" and P.lender_kind("한국투자증권") == "증권" and H.SURNAMES >= {"담", "김"}
assert A.loan_sum([{"loan": 100, "signed": "a"}, {"loan": 100, "signed": "a"}, {"loan": 100, "signed": "b"}]) == 200
# 납입 지연: 정정 묶음의 첫 날짜 기준, 2주 미만·이미 지난 날짜는 제외, 정정전 날짜는 같은 항목·같은 회차만
import delay as DL
def dl(prev, *evs):
    evs = list(evs); X.mark_duplicates(evs)
    DL.mark(evs, date(2026, 12, 23), 14, lambda e, now: prev)
    return [(e["detail"].get("delay") or {}).get("days") for e in evs]
assert dl(None, ev("20260915", U, 100, "2026-12-30"), ev("20261217", "[기재정정]" + U, 100, "2027-04-08", "2026-09-15")) == [None, 99]
assert dl(None, ev("20261201", U, 100, "2026-12-29"), ev("20261217", "[기재정정]" + U, 100, "2026-12-31", "2026-12-01")) == [None, None]
assert dl("2026-01-01", ev("20261001", "[기재정정]" + U, 100, "2026-11-30", "2026-08-01")) == [None]
assert dl("2026-10-30", ev("20261201", "[기재정정]" + U, 100, "2027-01-28", "2026-08-01")) == [90]
T = [[["정정항목", "정정사유", "정정 전", "정정 후"], ["8. 납입일", "일정 변경", "2026년 10월 30일", "2027년 01월 28일"], ["상장예정일", "일정 변경", "2026-01-01", "2027-01-28"],
      ["기타", "-", "가. 납입일 : 2026.09.30 상장일 2026.10.20", "가. 납입일 : 2027.01.28 상장일 2027.02.20"], ["납입일", "2회차", "2026-05-01", "2026-06-01"]]]
RX = next(x for k, x in C.CFG["details"]["specs"]["유상증자"]["dates"] if k == "납입일")
assert DL.prev_date(T, RX, "2027-01-28", C.norm, C.parse_date) == "2026-09-30"
assert DL.prev_date(T[:1], RX, "2027-03-01", C.norm, C.parse_date) is None
print("규칙 점검 통과")
