#!/usr/bin/env python3
"""
아침 메일 알림 — 일일 갱신이 끝난 data.json(암호화 전)에서 '전국 큰 건'만 골라 메일로 보낸다.

  1) 새 자금 유입 공시        유입 100억 이상, 최근 4일 안에 새로 나온 공시 (한 번만)
  2) 3일 안에 납입되는 자금    유입 100억 이상, 공시 원문의 납입일 기준
  3) 7일 안에 락업 해제        법인별 해제 평가액 합계 100억 이상
  4) 30일 안에 주식담보 만기    대주주(개인) 계약 중 담보권자가 한국투자증권이거나 저축은행·캐피탈인 것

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
import sys
from datetime import date, timedelta
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import collect as C  # noqa: E402

SITE = "https://gnlgus012-pixel.github.io/corp-cash-radar/"
SENT_PATH = C.CACHE_DIR / "alert_sent.json"
BIG = 100 * 10**8
KIS = ("한국투자증권",)


def eok(v) -> str:
    return "-" if v is None else f"{round(v / 1e8):,}억"


def d8(s: str) -> str:
    return f"{s[:4]}-{s[4:6]}-{s[6:]}" if s and len(s) == 8 and s.isdigit() else (s or "")


def dart(rn: str) -> str:
    return f"https://dart.fss.or.kr/dsaf001/main.do?rcpNo={rn}" if rn else ""


def build(data: dict, sent: dict, today: date) -> tuple[list, dict]:
    td = today.isoformat()
    d3, d7, d30 = (today + timedelta(days=n) for n in (3, 7, 30))
    since = (today - timedelta(days=4)).strftime("%Y%m%d")
    secs = []
    new_keys = {}

    ev = [e for e in data.get("events") or [] if e.get("type") == "유입"
          and not (e.get("detail") or {}).get("old") and not (e.get("detail") or {}).get("dup")]
    # 1) 새 유입 공시
    rows = []
    for e in sorted(ev, key=lambda e: -((e.get("detail") or {}).get("amount") or 0)):
        amt = (e.get("detail") or {}).get("amount") or 0
        k = "new:" + e["rcept_no"]
        if amt >= BIG and e["date"] >= since and k not in sent:
            pay = dict((e.get("detail") or {}).get("dates") or []).get("납입일", "")
            rows.append((e["corp_name"], e["category"], eok(amt), f"납입 {pay}" if pay else d8(e["date"]) + " 공시", dart(e["rcept_no"])))
            new_keys[k] = td
    secs.append(("새 자금 유입 공시 (100억 이상)", rows))

    # 2) 3일 안 납입
    rows = []
    for e in ev:
        amt = (e.get("detail") or {}).get("amount") or 0
        pay = dict((e.get("detail") or {}).get("dates") or []).get("납입일")
        if amt >= BIG and pay and td <= pay <= d3.isoformat():
            rows.append((e["corp_name"], e["category"], eok(amt), f"납입 {pay}", dart(e["rcept_no"])))
    rows.sort(key=lambda r: r[3])
    secs.append(("3일 안에 납입되는 자금 (100억 이상)", rows))

    # 3) 7일 안 락업 해제 (법인별 합계)
    by = {}
    for i in (data.get("lockup") or {}).get("items") or []:
        if i.get("date") and td <= i["date"] <= d7.isoformat():
            g = by.setdefault((i["corp_name"], i["date"]), {"amt": 0, "ppl": [], "rn": i.get("rcept_no")})
            g["amt"] += i.get("amount") or 0
            g["ppl"].append(i.get("person") or "")
    rows = [(cn, "락업 해제", eok(g["amt"]), f"{dt} · {g['ppl'][0]}{f' 외 {len(g['ppl']) - 1}명' if len(g['ppl']) > 1 else ''}", dart(g["rn"]))
            for (cn, dt), g in sorted(by.items(), key=lambda x: x[0][1]) if g["amt"] >= BIG]
    secs.append(("7일 안에 락업 해제 (법인별 100억 이상)", rows))

    # 4) 30일 안 주식담보 만기 (한투 / 저축은행·캐피탈)
    rows = []
    for i in (data.get("pledge") or {}).get("items") or []:
        if not i.get("is_person") or not i.get("end") or not (td <= i["end"] <= d30.isoformat()):
            continue
        kis = any(i.get("lender", "").startswith(k) for k in KIS)
        alt = i.get("lender_kind") in ("저축은행", "캐피탈·여신")
        if not (kis or alt):
            continue
        tag = "한투 담보" if kis else "대환 후보"
        loan = i.get("loan") or i.get("amount_set")
        rows.append((i["corp_name"], tag, eok(i.get("value")),
                     f"만기 {i['end']} · {i.get('person', '')} → {i.get('lender', '')[:16]}{f' · 대출 {eok(loan)}' if loan else ''}", dart(i.get("rcept_no"))))
    rows.sort(key=lambda r: r[3])
    secs.append(("30일 안에 주식담보 만기 (한투 담보·저축은행·캐피탈)", rows))
    # 같은 건이 정정공시로 여러 번 잡히면 한 줄만
    out = []
    for title, rows in secs:
        seen, uniq = set(), []
        for r in rows:
            if r[:4] not in seen:
                seen.add(r[:4]); uniq.append(r)
        out.append((title, uniq))
    return out, new_keys


def render(secs: list, today: date) -> tuple[str, str]:
    n = sum(len(r) for _, r in secs)
    subj = f"[법인WM 레이더] {today:%m/%d} 큰 건 {n}건" if n else f"[법인WM 레이더] {today:%m/%d} 오늘은 큰 건 없음"
    e = html.escape
    parts = [f'<div style="font-family:Apple SD Gothic Neo,Malgun Gothic,sans-serif;font-size:14px;color:#222;max-width:760px">',
             f'<h2 style="font-size:18px;margin:0 0 4px">법인WM AI 레이더 · {today:%Y.%m.%d} 아침 알림</h2>',
             f'<div style="color:#666;font-size:12.5px;margin-bottom:14px">전국 큰 건만 · 오늘 아침 갱신 데이터 기준 · <a href="{SITE}">사이트 열기</a></div>']
    for title, rows in secs:
        parts.append(f'<h3 style="font-size:15px;margin:18px 0 6px">{e(title)} <span style="color:#888;font-weight:400">{len(rows)}건</span></h3>')
        if not rows:
            parts.append('<div style="color:#999;font-size:13px">해당 없음</div>')
            continue
        parts.append('<table style="border-collapse:collapse;width:100%;font-size:13px">')
        for cn, kind, amt, info, url in rows[:30]:
            link = f'<a href="{url}" style="color:#1f6feb">원문</a>' if url else ""
            parts.append(f'<tr style="border-bottom:1px solid #eee"><td style="padding:6px 4px"><b>{e(cn)}</b></td>'
                         f'<td style="padding:6px 4px;color:#555">{e(kind)}</td><td style="padding:6px 4px;text-align:right;white-space:nowrap">{e(amt)}</td>'
                         f'<td style="padding:6px 4px;color:#555">{e(info)}</td><td style="padding:6px 4px">{link}</td></tr>')
        if len(rows) > 30:
            parts.append(f'<tr><td colspan="5" style="padding:6px 4px;color:#888">외 {len(rows) - 30}건은 사이트에서</td></tr>')
        parts.append("</table>")
    parts.append('<div style="color:#999;font-size:11.5px;margin-top:20px">금액은 공시 원문 기준이며 평가액은 최근 종가로 계산한 추정치입니다. 이 메일은 레이더 일일 갱신 후 자동 발송됩니다.</div></div>')
    return subj, "".join(parts)


def main() -> int:
    user, pw, to = (os.environ.get(k, "").strip() for k in ("ALERT_SMTP_USER", "ALERT_SMTP_PASS", "ALERT_TO"))
    if not (user and pw and to):
        C.log("메일 알림 설정(ALERT_SMTP_USER·ALERT_SMTP_PASS·ALERT_TO)이 없어 건너뜁니다.")
        return 0
    if not C.OUT_PATH.exists():
        C.warn("data.json 이 없어 메일 알림을 건너뜁니다.")
        return 0
    data = json.loads(C.OUT_PATH.read_text(encoding="utf-8"))
    today = C.now_kst().date()
    sent = C.load_json(SENT_PATH, {})
    cut = (today - timedelta(days=60)).isoformat()
    sent = {k: v for k, v in sent.items() if v >= cut}
    secs, new_keys = build(data, sent, today)
    subj, body = render(secs, today)
    if os.environ.get("ALERT_DRY"):
        Path(os.environ["ALERT_DRY"]).write_text(f"<h1>{html.escape(subj)}</h1>{body}", encoding="utf-8")
        C.log(f"메일 미리보기 저장 · 섹션별 {[len(r) for _, r in secs]}")
        return 0
    msg = MIMEMultipart("alternative")
    msg["Subject"], msg["From"], msg["To"] = subj, user, to
    msg.attach(MIMEText(body, "html", "utf-8"))
    try:
        with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=30) as s:
            s.login(user, pw)
            s.sendmail(user, [x.strip() for x in to.split(",") if x.strip()], msg.as_string())
    except Exception as ex:  # noqa: BLE001
        C.warn(f"메일 발송 실패 ({ex.__class__.__name__}) — 앱 비밀번호·주소를 확인하세요")
        return 0
    sent.update(new_keys)
    C.save_json(SENT_PATH, sent)
    C.log(f"메일 알림 발송 · 섹션별 건수 {[len(r) for _, r in secs]}")   # 이름 없이 건수만
    return 0


if __name__ == "__main__":
    sys.exit(main())
