#!/usr/bin/env python3
"""
주간 메일 알림(매주 월요일 08시, weekly_alert.yml) — 갱신이 끝난 data.json(암호화 전)에서 '전국 큰 건'만 골라 메일로 보낸다.

  1) 2주 안에 자금 들어오는 법인   유입 100억 이상, 원문 납입일이 오늘~14일 뒤 (새로 나온 공시는 NEW)
  2) 이번 주 주목할 공시          유입 100억 이상, 최근 7일 안 공시 중 1)에 없는 법인
  3) 2주 안에 락업 해제            법인별 해제 평가액 합계 100억 이상 (상장 주관사 함께)
  4) 2주 안에 주식담보 만기        대주주(개인) 계약, 담보주식금액 30억 이상 (증권·은행·저축은행·캐피탈, 한투 포함)
  각 거래에 대표주관·인수 증권사 / 메자닌·제3자배정 대상자 / 자사주 위탁 증권사를 붙인다 (deal_party.py)

필요한 GitHub Secrets (없으면 조용히 건너뜀)
  ALERT_SMTP_USER  보내는 Gmail 주소
  ALERT_SMTP_PASS  그 계정의 앱 비밀번호(16자리)
  ALERT_TO         받는 주소 (여러 개면 쉼표)
메일 본문에 대주주 이름이 들어가므로 로그에는 건수만 남긴다 (공개 저장소).
"""
from __future__ import annotations

import html
import json
import os
import smtplib
import time
import sys
from datetime import date, timedelta
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import collect as C  # noqa: E402
import deal_party as P  # noqa: E402

SITE = "https://gnlgus012-pixel.github.io/corp-cash-radar/"
BIG = 100 * 10**8
PAY_DAYS, LOCK_DAYS, PLEDGE_DAYS, NEW_DAYS = 14, 14, 14, 7
PLEDGE_MIN = 30 * 10**8
TOP_N = 15          # 섹션마다 금액 큰 순 15건만 (나머지는 사이트)
SKIP_CATS = ("차입", "자사주 처분", "자기사채 매도")
FIN_NAME = __import__("re").compile(r"증권$|증권\(주\)|보험|화재$|생명$|은행$|금융지주|캐피탈$|카드$|저축은행|자산운용|리츠|부동산투자회사|위탁관리|스팩|기업인수목적")
SEND_WEEKDAY = 0   # 월요일 아침만 발송 (ALERT_FORCE=1 이면 요일 무관)
KIS = "한국투자증권"
WD = "월화수목금토일"
MAX_ROWS = 80

# 색
INK, SUB, MUTE, LINE, BG = "#1d2433", "#5b6475", "#98a0ae", "#e8ebf0", "#f4f6f9"
ACCENT = {"pay": "#2563eb", "new": "#0f9d76", "lock": "#7c3aed", "pledge": "#e8590c"}


def eok(v) -> str:
    v = C.to_int(v)
    if v is None:
        return "-"
    e = v / 1e8
    return f"{e / 1e4:,.1f}조" if e >= 1e4 else f"{round(e):,}억"


def dart(rn: str) -> str:
    return f"https://dart.fss.or.kr/dsaf001/main.do?rcpNo={rn}" if rn else ""


def dday(s: str, today: date) -> str:
    n = (date.fromisoformat(s) - today).days
    return "D-DAY" if n == 0 else f"D-{n}"


def md(s: str) -> str:
    d = date.fromisoformat(s)
    return f"{d.month}/{d.day}({WD[d.weekday()]})"


def det(e: dict) -> dict:
    return e.get("detail") or {}


def amt(e: dict) -> int:
    return C.to_int(det(e).get("amount")) or 0


def pay_of(e: dict) -> str | None:
    return dict(det(e).get("dates") or []).get("납입일")


def loan_sum(rows: list[dict]) -> int:
    """같은 사람·담보권자·만기의 대출 합계. 대출 한 건에 담보를 여러 번 나눠 맡기면 같은 금액이 줄마다 반복 기재되므로
    체결일이 같고 금액도 같은 줄은 한 번만 더한다."""
    seen = {}
    for i in rows:
        v = C.to_int(i.get("loan")) or 0
        if v:
            seen[(v, i.get("signed"))] = v
    return sum(seen.values())


def item(corp, cat, amount, when, dd, parties, url, badges=(), note="", day=""):
    return {"corp": corp, "cat": cat, "amt": amount, "when": when, "dd": dd, "parties": parties,
            "url": url, "badges": list(badges), "note": note, "day": day}


def build(data: dict, today: date, party: dict) -> list:
    td = today.isoformat()
    since = C.ymd(today - timedelta(days=NEW_DAYS))
    ev = [e for e in data.get("events") or [] if e.get("type") == "유입" and not det(e).get("old") and not det(e).get("dup")]
    big = [e for e in ev if amt(e) >= BIG]

    def parties(e):
        return P.summary(party.get(e["rcept_no"]))

    def kis_badge(ps):
        return ["한투 참여"] if any(KIS in v for _, v in ps) else []

    # 영업 대상만: 금융사·채무상환용 자금·차입·자사주·자기사채 제외
    fin = {c["corp_code"] for c in data.get("companies") or [] if c.get("financial")}

    def target(e):
        if e["corp_code"] in fin or FIN_NAME.search(e["corp_name"]):
            return False
        if e["category"] in SKIP_CATS:
            return False
        u = dict(det(e).get("uses") or [])
        tot = sum(C.to_int(v) or 0 for v in u.values())
        return not (tot and (C.to_int(u.get("채무상환자금")) or 0) / tot >= 0.5)

    big = [e for e in big if target(e)]

    def dedup(lst):
        seen, out = set(), []
        for e in lst:
            k = (e["corp_name"], e["category"], amt(e), pay_of(e))
            if k not in seen:
                seen.add(k)
                out.append(e)
        return out

    def merged(corp_events, when_fn, dd_fn, day_fn, extra_badges=lambda es: []):
        """같은 법인 여러 건 → 한 줄 (유형 이어붙이고 금액 합산, 증권사·대상자 합침)"""
        rows = []
        for cn, es in corp_events.items():
            es.sort(key=lambda e: -amt(e))
            cats = []
            for e in es:
                if e["category"] not in cats:
                    cats.append(e["category"])
            ps = []
            for e in es:
                for lb, v in parties(e):
                    if (lb, v) not in ps:
                        ps.append((lb, v))
            tot = sum(amt(e) for e in es)
            rows.append(item(cn, " + ".join(cats) + (f" ({len(es)}건)" if len(es) > 1 else ""), eok(tot), when_fn(es), dd_fn(es),
                             ps[:3], dart(es[0]["rcept_no"]), extra_badges(es) + kis_badge(ps), day=day_fn(es))
                        | {"_amt": tot, "_ev": es})
        return rows

    # 1) 2주 안 납입
    pay_end = (today + timedelta(days=PAY_DAYS)).isoformat()
    by = {}
    for e in dedup(sorted(big, key=lambda e: (pay_of(e) or "", -amt(e)))):
        p = pay_of(e)
        if p and td <= p <= pay_end:
            by.setdefault(e["corp_name"], []).append(e)
    pay_rn = {e["rcept_no"] for es in by.values() for e in es}
    first = lambda es: min(pay_of(e) for e in es)
    pay_rows = merged(by, lambda es: f"납입 {md(first(es))}", lambda es: dday(first(es), today), first,
                      lambda es: ["NEW"] if any(e["date"] >= since for e in es) else [])

    # 2) 지난 1주 새 큰 공시 (1에 없는 것)
    by = {}
    for e in dedup(sorted(big, key=lambda e: -amt(e))):
        if e["date"] >= since and e["rcept_no"] not in pay_rn and e["corp_name"] not in {r["corp"] for r in pay_rows}:
            by.setdefault(e["corp_name"], []).append(e)

    def new_when(es):
        p = pay_of(es[0])
        return f"납입 {md(p)}" if p and p >= td else f"{int(es[0]['date'][4:6])}/{int(es[0]['date'][6:])} 공시"
    new_rows = merged(by, new_when, lambda es: "", lambda es: "")
    new_rows.sort(key=lambda r: -r["_amt"])

    # 3) 2주 안 락업 해제
    lock_end = (today + timedelta(days=LOCK_DAYS)).isoformat()
    uw = data.get("underwriter") or {}
    by = {}
    for i in (data.get("lockup") or {}).get("items") or []:
        if i.get("date") and td <= i["date"] <= lock_end:
            g = by.setdefault((i["corp_code"], i["corp_name"], i["date"]), {"amt": 0, "ppl": [], "rn": i.get("rcept_no")})
            g["amt"] += i.get("amount") or 0
            if i.get("person") and i["person"] not in g["ppl"]:
                g["ppl"].append(i["person"])
    lock_rows = []
    for (cc, cn, dt), g in sorted(by.items(), key=lambda x: x[0][2]):
        if g["amt"] < BIG:
            continue
        u = uw.get(cc) or {}
        ps = [("상장 주관", "·".join(u["lead"][:2]))] if u.get("lead") else []
        who = (g["ppl"][0] + (f" 외 {len(g['ppl']) - 1}명" if len(g["ppl"]) > 1 else "")) if g["ppl"] else ""
        lock_rows.append(item(cn, who or "락업 해제", eok(g["amt"]), f"해제 {md(dt)}", dday(dt, today), ps, dart(g["rn"]),
                              kis_badge(ps), day=dt) | {"_amt": g["amt"]})

    # 4) 2주 안 주식담보 만기
    pl_end = (today + timedelta(days=PLEDGE_DAYS)).isoformat()
    grp = {}
    for i in (data.get("pledge") or {}).get("items") or []:
        if not i.get("is_person") or not i.get("end") or not (td <= i["end"] <= pl_end):
            continue
        lender = i.get("lender") or ""
        kis = lender.startswith(KIS)
        if not (kis or i.get("lender_kind") in ("증권", "은행", "저축은행", "캐피탈·여신")):
            continue
        g = grp.setdefault((i["end"], i["corp_name"], i.get("person") or "", lender), {"val": 0, "rows": [], "n": 0, "kis": kis, "rn": i.get("rcept_no")})
        g["val"] += i.get("value") or 0
        g["rows"].append(i)
        g["n"] += 1
    for g in grp.values():
        g["loan"] = loan_sum(g["rows"])
    pl_rows = []
    for (end, cn, person, lender), g in sorted(grp.items(), key=lambda x: (x[0][0], -x[1]["val"])):
        if g["val"] < PLEDGE_MIN:
            continue   # 담보 평가액 30억 이상만
        ps = ([("담보권자", lender[:20]), ("대출금액", eok(g["loan"]) if g["loan"] else "공시에 없음"), ("담보주식금액", eok(g["val"]))]
              + ([("계약", f"{g['n']}건")] if g["n"] > 1 else []))
        big_no, big_lb = (eok(g["loan"]), "대출") if g["loan"] else (eok(g["val"]), "담보주식")
        pl_rows.append(item(cn, person or "대주주", big_no, f"만기 {md(end)}", dday(end, today), ps, dart(g["rn"]),
                            ["한투 담보"] if g["kis"] else ["타사 담보"], day=end) | {"_amt": g["val"], "amt_label": big_lb})

    def top(rows, by_day=True):
        """금액 큰 순 TOP_N 만 남기고, 일정 섹션은 날짜순으로 다시 정렬"""
        keep = sorted(rows, key=lambda r: -r["_amt"])[:TOP_N]
        if by_day:
            keep.sort(key=lambda r: (r["day"], -r["_amt"]))
        return keep, len(rows)

    tail = f"금액 큰 순 {TOP_N}건"
    secs = [
        ("pay", "2주 안에 자금 들어오는 법인", f"유입 100억 이상 · 납입일 기준 · {tail} · NEW는 지난주 신규 공시", *top(pay_rows)),
        ("new", "이번 주 주목할 공시", f"지난주 나온 자금유입 공시 · 100억 이상 · 위 목록에 없는 법인 · {tail}", *top(new_rows, False)),
        ("lock", "2주 안에 락업 해제", f"법인별 해제 평가액 합계 100억 이상 · 최근 종가 기준 · {tail}", *top(lock_rows)),
        ("pledge", "2주 안에 주식담보 만기", f"대주주 개인 · 타사 담보(대환 후보) 중심 + 한투 담보 · 담보주식금액 30억 이상(최근 종가 기준) · {tail}", *top(pl_rows)),
    ]
    return secs


def freshness(data: dict, today: date) -> tuple[str, str]:
    """(기준 시각 문구, 경고 문구) — 갱신이 밀렸거나 금액을 못 읽은 공시가 많으면 메일에 그대로 적는다"""
    m = data.get("meta") or {}
    g = str(m.get("generated_at") or "")
    base = f"{int(g[5:7])}/{int(g[8:10])} {g[11:16]} 갱신 데이터 기준" if len(g) >= 16 else "갱신 시각 미상"
    w = []
    if g[:10] != today.isoformat():
        w.append("오늘 아침 갱신이 아직 반영되지 않은 데이터입니다")
    miss = (m.get("stats") or {}).get("detail_missing_7d") or 0
    if miss >= 15:
        w.append(f"최근 7일 공시 {miss}건은 금액을 아직 읽지 못해 빠져 있을 수 있습니다")
    return base, " · ".join(w)


def render(secs: list, today: date, base: str = "", warn: str = "") -> tuple[str, str]:
    e = html.escape
    subj = f"[법인WM AI 레이더] 주간 섭외 브리핑 ({today.month}/{today.day})"
    font = "font-family:'Apple SD Gothic Neo','Malgun Gothic','맑은 고딕',sans-serif"
    out = [f'<div style="background:{BG};padding:24px 0;{font}"><table role="presentation" align="center" cellpadding="0" cellspacing="0" '
           f'style="width:100%;max-width:680px;margin:0 auto;border-collapse:collapse">']
    # 머리
    out.append(f'<tr><td style="background:{INK};border-radius:14px 14px 0 0;padding:22px 26px">'
               f'<div style="color:#9fb0cc;font-size:12px;letter-spacing:.5px">법인WM AI 레이더 · 매주 월요일</div>'
               f'<div style="color:#fff;font-size:22px;font-weight:700;margin-top:4px">주간 섭외 브리핑 · {today.month}/{today.day}({WD[today.weekday()]})</div>'
               f'<div style="color:#9fb0cc;font-size:12.5px;margin-top:6px">전국 · {e(base)} · 앞으로 2주 일정과 지난 1주 새 공시</div>'
               + (f'<div style="color:#ffd8a8;font-size:12.5px;margin-top:6px">주의: {e(warn)}</div>' if warn else "") + '</td></tr>')
    # 요약 칩
    chips = "".join(
        f'<td style="width:25%;padding:12px 6px;text-align:center;border-right:1px solid {LINE}">'
        f'<div style="font-size:20px;font-weight:700;color:{ACCENT[k]}">{len(r)}</div>'
        f'<div style="font-size:11.5px;color:{SUB};margin-top:2px">{e(t.replace("2주 안에 ", "").replace("30일 안에 ", "").replace("이번 주 주목할 공시", "주목할 공시"))}</div></td>'
        for k, t, _, r, _ in secs)
    out.append(f'<tr><td style="background:#fff;border-bottom:1px solid {LINE}"><table role="presentation" width="100%" cellpadding="0" cellspacing="0"><tr>{chips}</tr></table></td></tr>')
    # 섹션
    for k, title, desc, rows, total in secs:
        c = ACCENT[k]
        out.append(f'<tr><td style="background:#fff;padding:22px 26px 8px">'
                   f'<div style="border-left:4px solid {c};padding-left:10px"><span style="font-size:16px;font-weight:700;color:{INK}">{e(title)}</span>'
                   f'<span style="font-size:13px;color:{c};font-weight:700;margin-left:6px">{len(rows)}</span>'
                   + (f'<span style="font-size:12px;color:{MUTE};margin-left:4px">/ 전체 {total}</span>' if total > len(rows) else "") +
                   f'<div style="font-size:12px;color:{MUTE};margin-top:2px">{e(desc)}</div></div></td></tr>')
        if not rows:
            out.append(f'<tr><td style="background:#fff;padding:4px 26px 14px;font-size:13px;color:{MUTE}">해당 없음</td></tr>')
            continue
        last_day = None
        for r in rows[:MAX_ROWS]:
            if r["day"] and r["day"] != last_day:
                last_day = r["day"]
                nday = sum(1 for x in rows if x["day"] == r["day"])
                out.append(f'<tr><td style="background:#fff;padding:14px 26px 2px"><span style="display:inline-block;background:{BG};'
                           f'border-radius:6px;padding:3px 9px;font-size:12px;font-weight:700;color:{INK}">{e(md(r["day"]))}'
                           f' <span style="color:{c}">{e(dday(r["day"], today))}</span>'
                           f' <span style="color:{MUTE};font-weight:400">· {nday}건</span></span></td></tr>')
            badges = "".join(
                f'<span style="display:inline-block;font-size:10.5px;font-weight:700;padding:1px 6px;border-radius:4px;margin-left:5px;'
                f'{"background:#e7f6f0;color:#0f9d76" if b == "NEW" else "background:#fff1e6;color:#e8590c" if b in ("한투 참여", "한투 담보") else "background:#eef4ff;color:#2563eb" if b == "타사 담보" else "background:#f1ecff;color:#7c3aed"}">{e(b)}</span>'
                for b in r["badges"])
            meta = [] if r["day"] else [f'<b style="color:{INK}">{e(r["when"])}</b>']
            meta += [f'{e(lb)} <span style="color:{INK}">{e(v)}</span>' for lb, v in r["parties"]]
            if r["note"]:
                meta.append(e(r["note"]))
            link = f'<a href="{r["url"]}" style="color:{c};text-decoration:none;font-size:12px">원문 ›</a>' if r["url"] else ""
            if not meta:
                out.append(
                    f'<tr><td style="background:#fff;padding:0 26px"><table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
                    f'style="border-bottom:1px solid {LINE}"><tr>'
                    f'<td style="padding:11px 0;font-size:14.5px;font-weight:700;color:{INK}">{e(r["corp"])}'
                    f'<span style="font-size:12px;font-weight:400;color:{SUB};margin-left:6px">{e(r["cat"])}</span>{badges}</td>'
                    f'<td style="padding:11px 0;text-align:right;white-space:nowrap">' + (f'<span style="font-size:11.5px;font-weight:400;color:{MUTE};margin-right:4px">{e(r["amt_label"])}</span>' if r.get("amt_label") else "") + f'<span style="font-size:15px;font-weight:700;color:{INK}">{e(r["amt"])}</span>'
                    f'&nbsp;&nbsp;{link}</td></tr></table></td></tr>')
                continue
            out.append(
                f'<tr><td style="background:#fff;padding:0 26px"><table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
                f'style="border-bottom:1px solid {LINE}"><tr>'
                f'<td style="padding:11px 0 3px;font-size:14.5px;font-weight:700;color:{INK}">{e(r["corp"])}'
                f'<span style="font-size:12px;font-weight:400;color:{SUB};margin-left:6px">{e(r["cat"])}</span>{badges}</td>'
                f'<td style="padding:11px 0 3px;text-align:right;font-size:15px;font-weight:700;color:{INK};white-space:nowrap">' + (f'<span style="font-size:11.5px;font-weight:400;color:{MUTE};margin-right:4px">{e(r["amt_label"])}</span>' if r.get("amt_label") else "") + f'{e(r["amt"])}</td></tr>'
                f'<tr><td style="padding:0 0 11px;font-size:12.5px;color:{SUB};line-height:1.6">{" · ".join(meta) or "&nbsp;"}</td>'
                f'<td style="padding:0 0 11px;text-align:right;white-space:nowrap;vertical-align:top">{link}</td></tr></table></td></tr>')
        if total > len(rows):
            out.append(f'<tr><td style="background:#fff;padding:10px 26px 4px;font-size:12.5px;color:{MUTE}">외 {total - len(rows)}건은 '
                       f'<a href="{SITE}" style="color:{c};text-decoration:none">레이더 사이트</a>에서 확인</td></tr>')
        out.append('<tr><td style="background:#fff;height:8px"></td></tr>')
    out.append(f'<tr><td style="background:#fff;border-radius:0 0 14px 14px;padding:18px 26px 22px;text-align:center">'
               f'<a href="{SITE}" style="display:inline-block;background:{INK};color:#fff;text-decoration:none;font-size:13.5px;font-weight:700;padding:10px 22px;border-radius:8px">레이더에서 자세히 보기</a></td></tr>')
    out.append(f'<tr><td style="padding:14px 26px;font-size:11px;color:{MUTE};line-height:1.6;text-align:center">'
               f'금액·일정은 공시 원문 기준이며 락업·담보 평가액은 최근 종가로 계산한 추정치입니다.<br>'
               f'증권사·대상자는 증권신고서 인수인 정보와 원문 표에서 자동으로 읽은 값이라 원문으로 확인해 주세요.</td></tr>')
    out.append("</table></div>")
    return subj, "".join(out)


SEND_TRIES = 4


def main() -> int:
    user, pw, to = (os.environ.get(k, "").strip() for k in ("ALERT_SMTP_USER", "ALERT_SMTP_PASS", "ALERT_TO"))
    dry = os.environ.get("ALERT_DRY")
    if not (user and pw and to) and not dry:
        C.log("메일 알림 설정(ALERT_SMTP_USER·ALERT_SMTP_PASS·ALERT_TO)이 없어 건너뜁니다.")
        return 0
    if not C.OUT_PATH.exists():
        C.warn("data.json 이 없어 메일 알림을 건너뜁니다.")
        return 0
    if C.now_kst().weekday() != SEND_WEEKDAY and not os.environ.get("ALERT_FORCE") and not dry:
        C.log("주간 메일은 월요일에만 보냅니다.")
        return 0
    data = json.loads(C.OUT_PATH.read_text(encoding="utf-8"))
    today = C.now_kst().date()
    # 거래 증권사·대상자: 실제로 메일에 실릴 거래만 조회 (접수번호별 캐시)
    party = C.load_json(P.STORE_PATH, {})
    secs = build(data, today, party)
    if C.DART_KEY:
        shown = [e for _, _, _, rows, _ in secs for r in rows for e in r.get("_ev") or []]
        try:
            C.log(f"거래 증권사 조회 {P.lookup(shown, party)}건")
        except (C.OutOfTime, C.DartError) as ex:
            C.warn(f"거래 증권사 조회 중단 ({ex.__class__.__name__})")
        C.save_json(P.STORE_PATH, party)
        secs = build(data, today, party)
    subj, body = render(secs, today, *freshness(data, today))
    counts = [f"{len(r)}/{t}" for _, _, _, r, t in secs]
    if dry:
        Path(dry).write_text(body, encoding="utf-8")
        C.log(f"메일 미리보기 저장 · 섹션별 {counts}")
        return 0
    msg = MIMEMultipart("alternative")
    msg["Subject"], msg["From"], msg["To"] = subj, user, to
    msg.attach(MIMEText(body, "html", "utf-8"))
    for i in range(SEND_TRIES):
        step = "접속"
        try:
            with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=30) as srv:
                step = "로그인"
                srv.ehlo()
                srv.esmtp_features["auth"] = "PLAIN"   # 여러 방식을 차례로 시도하면 구글이 연결을 끊어 '비밀번호 불일치'가 '연결 끊김'으로 보임
                srv.login(user, pw)
                step = "발송"
                bad = srv.sendmail(user, [x.strip() for x in to.split(",") if x.strip()], msg.as_string())
                step = "완료"
            break
        except Exception as ex:  # noqa: BLE001
            if step == "완료":       # 메일은 접수됐고 연결을 닫다가 난 오류 — 다시 보내면 두 번 감
                break
            why = f"{step} 단계 {ex.__class__.__name__} {getattr(ex, 'smtp_code', '')}".strip()
            # 연결 끊김·일시 오류(4xx)만 다시 시도. 비밀번호·주소 오류는 반복해도 같으므로 바로 끝냄
            retry = isinstance(ex, (OSError, smtplib.SMTPServerDisconnected)) and not isinstance(ex, smtplib.SMTPResponseException) \
                or 400 <= (getattr(ex, "smtp_code", 0) or 0) < 500
            if isinstance(ex, smtplib.SMTPRecipientsRefused):
                retry = False
            if not retry or i == SEND_TRIES - 1:
                C.warn(f"메일 발송 실패 ({why}, {i + 1}번 시도)" + ("" if retry else " — 앱 비밀번호·주소를 확인하세요"))
                return 1   # 실패로 끝내야 GitHub 실패 알림이 가고, 뒤따르는 예약 실행이 다시 시도한다
            C.log(f"메일 발송 재시도 예정 ({why}) — {60 * (i + 1)}초 뒤")
            time.sleep(60 * (i + 1))
    if bad:
        C.warn(f"받는 사람 중 {len(bad)}명은 주소 오류로 못 보냄 — ALERT_TO 를 확인하세요")
    C.log(f"메일 알림 발송 · 섹션별 건수 {counts}")   # 이름 없이 건수만
    return 0


if __name__ == "__main__":
    sys.exit(main())
