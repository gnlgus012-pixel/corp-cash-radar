#!/usr/bin/env python3
"""
납입 지연 — 들어오기로 한 돈의 날짜가 정정공시로 계속 밀리는 건을 표시한다.

  기준  : 처음 확인된 날짜보다 min_days(기본 14일) 이상 밀렸고, 아직 그 날짜가 지나지 않은 건.
          날짜가 지나고 추가 정정이 없으면 들어온 것으로 보고 표시를 뗀다(공시가 늦게 올라오는 것을 감안해 GRACE일 여유).
  처음  : 같은 거래로 묶인 앞 공시(dedupe.py)의 날짜. 맨 앞 공시도 정정본이면 원문의 '정정전' 날짜까지 읽는다.
          (공시 목록은 최종본만 주므로 그 이전 연기는 안 잡힐 수 있다 — '확인된' 지연일수는 최소치)
표시: detail.delay = {"from": 처음 날짜, "to": 지금 날짜, "days": 밀린 일수, "label": "납입"|"대금"}
"""
from __future__ import annotations

import re
from datetime import date, timedelta

KEY = {"유상증자": ("납입일", "납입"), "메자닌 발행": ("납입일", "납입"), "신종자본증권 발행": ("납입일", "납입"),
       "자기사채 매도": ("매도일", "대금"), "지분 매각": ("양도예정일", "대금"),
       "자산 매각": ("양도예정일", "대금"), "사업 매각": ("양도예정일", "대금")}
GRACE = 3


def pay_of(e: dict) -> str | None:
    k = KEY.get(e["category"])
    return dict((e.get("detail") or {}).get("dates") or []).get(k[0]) if k else None


def prev_date(tables: list[list[list[str]]], label_rx: str, now: str, norm, parse_date) -> str | None:
    """정정 대조표에서 '정정후'가 지금 날짜와 같은 행의 '정정전' 날짜. 다른 회차·다른 항목의 날짜는 쓰지 않는다."""
    rx, found = re.compile(label_rx), []
    for trs in tables:
        pos = None
        for r in trs:
            nr = [norm(c) for c in r]
            if "정정전" in nr and "정정후" in nr:
                pos = nr.index("정정전") - len(nr), nr.index("정정후") - len(nr)   # 항목 셀 병합 대비 오른쪽 기준
                continue
            if not pos or len(r) < -pos[0]:
                continue
            before, after = r[pos[0]], r[pos[1]]
            if any(rx.search(norm(c)) for c in r[: len(r) + pos[0]]):
                b, a = parse_date(before), parse_date(after)
            else:                        # 한 칸에 여러 항목을 몰아 쓴 경우: 칸 안의 '납입일 …' 뒤 날짜
                b, a = (parse_date(m[1]) if (m := re.search(r"(?:납입|매도|양도예정|처분예정)\s*(?:예정)?\s*(?:기)?\s*일\s*자?([^가-힣]{0,12}20\d{2}\s*[-./년]\s*\d{1,2}\s*[-./월]\s*\d{1,2})", c)) else None
                        for c in (before, after))
            if a == now and b and b < a:
                found.append(b)
    return min(found) if found else None


def mark(events: list[dict], today: date, min_days: int, read_prev=None) -> int:
    """read_prev(e, 날짜) → 정정전 날짜 또는 None"""
    by_new = {}
    for e in events:
        d = e.get("detail") or {}
        d.pop("delay", None)
        if d.get("superseded_by"):
            by_new[d["superseded_by"]] = e
    floor, n = (today - timedelta(days=GRACE)).isoformat(), 0
    for e in events:
        d, now = e.get("detail") or {}, pay_of(e)
        if not now or d.get("dup") or d.get("old") or now < floor:
            continue
        root, seen = e, set()
        while root["rcept_no"] in by_new and root["rcept_no"] not in seen:
            seen.add(root["rcept_no"])
            root = by_new[root["rcept_no"]]
        first = pay_of(root) or now
        if "정정]" in root["report_nm"] and read_prev:
            first = read_prev(root, first) or first
        days = (date.fromisoformat(now) - date.fromisoformat(first)).days
        if days >= min_days:
            d["delay"] = {"from": first, "to": now, "days": days, "label": KEY[e["category"]][1]}
            n += 1
    return n
