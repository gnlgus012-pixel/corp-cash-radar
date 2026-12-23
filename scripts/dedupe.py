#!/usr/bin/env python3
"""
같은 거래를 한 건으로 — 정정·확정 공시가 따로따로 살아 있어 두 번 세는 것을 막고,
반대로 금액만 같은 별개 거래(분기 배당, 납입일이 다른 두 회차 등)를 숨기지 않는다.

  증권신고서(IPO·공모증자·회사채) : [기재정정]·[첨부정정]·[발행조건확정] 은 앞 신고서를 대체
  결정 공시                      : 정정공시의 '최초제출일' = 원공시 접수일(또는 같은 최초제출일의 앞 정정) 로 연결.
                                  같은 날 여러 회차면 금액이 같은 것 → 납입일 같은 것 → 금액이 가까운 것 순으로 1:1 연결
  영구 CB·BW                     : 메자닌 결정과 신종자본증권 결정이 함께 나오면 메자닌 쪽 한 건으로

표시: detail.dup=True 이고, superseded_by(이후 공시 번호) 또는 same_as(함께 낸 공시 번호)
"""
from __future__ import annotations

import re
from datetime import date

KEY_DATES = ("납입일", "양수예정일", "양도예정일", "지급예정일", "기간 시작", "취득일", "매도일", "차입일", "차입일(결의일)", "대여 시작", "상환일")
OFFER_GAP = {"채무": 60, "지분": 200}


def _d(s: str) -> date:
    return date.fromisoformat(s if "-" in s else f"{s[:4]}-{s[4:6]}-{s[6:8]}")


def _iso(s: str) -> str:
    return f"{s[:4]}-{s[4:6]}-{s[6:8]}"


def base_name(nm: str) -> str:
    return re.sub(r"\s+", "", re.sub(r"^(\[[^\]]*\])+", "", nm or ""))


def _dates(e: dict) -> dict:
    return dict((e.get("detail") or {}).get("dates") or [])


def _key(e: dict) -> str | None:
    dt = _dates(e)
    return next((dt[k] for k in KEY_DATES if dt.get(k)), None)


def _amt(e: dict):
    return (e.get("detail") or {}).get("amount")


def _supersede(old: dict, new: dict) -> None:
    old["detail"]["dup"] = True
    old["detail"]["superseded_by"] = new["rcept_no"]


def _offers(evs: list[dict], gap: int, pay_gap: int | None = None) -> None:
    chains: list[dict] = []   # 각 공모의 가장 최근 신고서
    for e in evs:
        if e["report_nm"].lstrip().startswith("["):
            near = [c for c in chains if (_d(e["date"]) - _d(c["date"])).days <= gap]
            if pay_gap is not None:   # 회사채: 납입일이 크게 다르면 다른 회차의 발행
                near = [c for c in near if not (_key(c) and _key(e)) or abs((_d(_key(c)) - _d(_key(e))).days) <= pay_gap]
            same = [c for c in near if _key(c) and _key(c) == _key(e)]
            prev = (same or near)[-1] if near else None
            if prev:
                _supersede(prev, e)
                chains.remove(prev)
        chains.append(e)


def _match(e: dict, o: dict) -> tuple | None:
    """정정 e 가 앞 공시 o 를 고친 것으로 볼 수 있으면 (가까울수록 작은) 점수, 아니면 None"""
    a, b, k, k2 = _amt(e), _amt(o), _key(e), _key(o)
    if o["rcept_no"] >= e["rcept_no"] or (o["date"] >= e["date"] and not (a == b and k == k2)):
        return None
    ff = e["detail"].get("first_filed")
    if ff:
        # 저녁에 낸 공시는 접수일이 다음 영업일로 잡혀 최초제출일과 며칠 어긋남. 금액·일정이 모두 같으면 같은 건
        near = 0 <= (_d(o["date"]) - _d(ff)).days <= 4
        if not near and o["detail"].get("first_filed") != ff and not (a and a == b and k and k == k2):
            return None
    elif not a or a != b or (_d(e["date"]) - _d(o["date"])).days > 200:
        return None
    m, m2 = _dates(e).get("만기일"), _dates(o).get("만기일")
    far = bool(m and m2 and abs((_d(m) - _d(m2)).days) > 400)
    if far and a != b and k != k2:
        return None      # 만기·금액·납입일이 모두 다르면 다른 회차 (만기만 다르면 영구채로 조건을 바꾼 정정일 수 있음)
    if a and b and not (0.2 <= a / b <= 5):
        return None
    return (a != b) + (k != k2) + (a != b and k != k2) + far, a != b, abs(a - b) / max(a, b) if a and b else 1.0, -int(o["rcept_no"])


def _decisions(evs: list[dict]) -> None:
    pool: list[dict] = []
    days: dict[str, list] = {}
    for e in evs:
        days.setdefault(e["date"], []).append(e)
    for day in days.values():            # 같은 날 나온 여러 회차의 정정은 한꺼번에 놓고 가장 잘 맞는 짝부터 연결
        fixes = [e for e in day if e.get("correction") and (_amt(e) or _key(e))]   # 아무것도 못 읽은 정정은 원공시를 숨기지 않음
        pairs = []
        for e in fixes:
            cand = [(sc, o) for o in pool + [x for x in day if x is not e] if (sc := _match(e, o))]
            for sc, o in cand:
                if sc[0] >= 3 and len(cand) > 1 and len(fixes) > 1:
                    continue             # 금액도 날짜도 다르고 후보가 여럿이면 짝을 단정하지 않음
                pairs.append((sc, e["rcept_no"], o["rcept_no"], e, o))
        used_e, used_o = set(), set()
        for _, er, orn, e, o in sorted(pairs, key=lambda x: x[:3]):
            if er in used_e or orn in used_o:
                continue
            used_e.add(er)
            used_o.add(orn)
            _supersede(o, e)
        for e in day:
            if e in fixes:
                continue
            a = _amt(e)                  # 정정 표시 없이 며칠 안에 금액·일정이 모두 같으면 같은 결정을 다시 낸 것
            o = next((o for o in reversed(pool) if a and not o["detail"].get("dup") and _amt(o) == a and _dates(o) == _dates(e)
                      and (_d(e["date"]) - _d(o["date"])).days <= 10), None)
            if o:
                _supersede(o, e)
            pool.append(e)
        pool = [o for o in pool + fixes if not o["detail"].get("dup")]


def mark_duplicates(events: list[dict]) -> dict:
    groups: dict[tuple, list] = {}
    for e in events:
        d = e.get("detail")
        if not d:
            continue
        for x in ("dup", "superseded_by", "same_as"):
            d.pop(x, None)
        groups.setdefault((e["corp_code"], base_name(e["report_nm"])), []).append(e)
    for (_, bn), evs in groups.items():
        evs.sort(key=lambda e: e["rcept_no"])
        if bn.startswith("증권신고서"):
            _offers(evs, OFFER_GAP["채무"], 10) if "채무" in bn else _offers(evs, OFFER_GAP["지분"])
        else:
            _decisions(evs)
    mez = {}
    for e in events:
        if e["category"] == "메자닌 발행" and e.get("detail") and not e["detail"].get("dup"):
            mez.setdefault((e["corp_code"], _amt(e), _dates(e).get("납입일")), []).append(e)
    for e in events:
        if e["category"] == "신종자본증권 발행" and e.get("detail") and not e["detail"].get("dup") and _amt(e) and _dates(e).get("납입일"):
            tw = mez.get((e["corp_code"], _amt(e), _dates(e)["납입일"]))
            if tw:
                e["detail"]["dup"] = True
                e["detail"]["same_as"] = tw.pop()["rcept_no"]
                if not tw:
                    del mez[(e["corp_code"], _amt(e), _dates(e)["납입일"])]
    return {"정정으로 대체": sum(1 for e in events if (e.get("detail") or {}).get("superseded_by")),
            "영구 메자닌 짝": sum(1 for e in events if (e.get("detail") or {}).get("same_as"))}
