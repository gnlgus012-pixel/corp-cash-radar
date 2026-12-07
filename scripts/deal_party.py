#!/usr/bin/env python3
"""
거래 상대 증권사·투자자 — 아침 메일 알림에 붙이는 '누가 이 거래를 했나' 정보 (접수번호별 캐시)

  회사채·신종자본증권(공모)  : 증권신고서 주요정보 bdRs.json 의 인수인 묶음 → 대표주관·인수
  IPO·공모/주주배정 유상증자 : 증권신고서 주요정보 estkRs.json 의 인수인 묶음 → 대표주관·인수
  메자닌(사모)              : 원문 '대상자별 사채발행내역' 표 → 발행대상자 / 원문의 대표주관회사
  제3자배정 유상증자         : 원문 '제3자배정 대상자' 표 → 배정대상자
  자사주 처분               : 원문 '위탁투자중개업자' → 처분 위탁 증권사

결과: {rcept_no: {"lead": [...], "under": [...], "buyers": [...], "broker": str, "v": VER}}
대상자에는 개인 이름이 있을 수 있어 로그·공개 파일에는 건수만 남긴다.

--probe <out.json> : 유형별 최근 큰 건 몇 개를 조회해 결과와 원문 표 일부를 저장 (검증용, 암호화해서 확인)
"""
from __future__ import annotations

import json
import re
import sys
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import collect as C  # noqa: E402
import underwriter as U  # noqa: E402

STORE_PATH = C.CACHE_DIR / "deal_party.json"
VER = 3
MAX_CALLS = 150

OFFER_RX = re.compile(r"공모|주주배정|실권")
HEAD_RX = re.compile(r"^(?:\d+\.?)?(?:사채)?(?:발행|배정|제3자배정|제삼자배정)?대상자(?:명|성명)?(?:\(.*\))?$|^성명\(법인명\)$|^대상자$")
STOP_RX = re.compile(r"^(?:합계|총계|계|소계|-|해당사항없음|해당없음|없음|명칭|성명|법인명)$|^【|^\(\d+\)|^\d+\.")


def split_firms(s) -> list[str]:
    """'1) 삼성증권(…) 2) NH투자증권(…)' · '유안타증권, 한국투자증권' → 각각 정리"""
    s = re.sub(r"\((?!주\))[^)]*\)?", " ", str(s or ""))   # 영문 병기 등 괄호 제거
    parts = re.split(r"\s*(?:\d+\s*\)|,|/|·|\n)\s*", s)
    out = []
    for p in parts:
        f = clean_firm(p)
        if f and f not in out and not re.fullmatch(r"[\W\d]+", f):
            out.append(f)
    return out


def clean_firm(s: str) -> str:
    """'1)삼성증권(Samsung Securities…' → '삼성증권'"""
    s = re.sub(r"^\s*\d+\s*[).]\s*", "", str(s or ""))
    s = re.sub(r"\s*\((?![주])[^)]*\)?\s*$", "", s) if re.search(r"[가-힣]", s.split("(")[0]) else s
    s = re.sub(r"㈜|\(주\)|주식회사", "", s)
    return re.sub(r"\s+", " ", s).strip()[:40]


ALIAS = {"엔에이치투자증권": "NH투자증권", "케이비증권": "KB증권", "아이비케이투자증권": "IBK투자증권", "비엔케이투자증권": "BNK투자증권",
         "디비금융투자": "DB증권", "디비증권": "DB증권", "에스케이증권": "SK증권", "유안타증권": "유안타증권", "아이엠증권": "iM증권"}


def disp(names) -> list[str]:
    out = []
    for n in names or []:
        n = ALIAS.get(n.replace(" ", ""), n)
        if n not in out:
            out.append(n)
    return out


def _d(s: str) -> date:
    return date.fromisoformat(s) if "-" in s else C.parse_ymd(s)


def kind_of(e: dict) -> str | None:
    cat = e.get("category")
    texts = dict((e.get("detail") or {}).get("texts") or [])
    if cat in ("회사채 발행", "신종자본증권 발행"):
        return "bond"
    if cat == "IPO 공모":
        return "equity"
    if cat == "유상증자":
        how = str(texts.get("증자방식") or "")
        if "제3자" in how:
            return "doc_alloc"
        if OFFER_RX.search(how) or "증권신고서" in (e.get("report_nm") or ""):
            return "equity"
        return None
    if cat == "메자닌 발행":
        return "doc_mezz"
    if cat == "자사주 처분":
        return "doc_treasury"
    return None


def names_under_header(rows: list[list[str]]) -> tuple[list[str], list[list[str]]]:
    """표 머리글에 '…대상자(명)'가 있는 열에서 아래 행 값들을 모은다 (합계·숫자·날짜가 나오면 멈춤)"""
    for i, r in enumerate(rows):
        nr = [C.norm(c) for c in r]
        j = next((k for k, c in enumerate(nr) if HEAD_RX.match(c)), None)
        if j is None:
            continue
        got = []
        for r2 in rows[i + 1:i + 30]:
            if len(r2) <= j:
                break
            v = re.sub(r"\s+", " ", r2[j]).strip()
            nv = C.norm(v)
            if not nv or STOP_RX.match(nv) or HEAD_RX.match(nv) or re.fullmatch(r"[\d,.\-%()원주]+", nv) or C.DATE_RE.search(v):
                break
            v = clean_firm(v)
            if v and v not in got:
                got.append(v)
        if got:
            return got, [x[:6] for x in rows[i:i + 6]]
    return [], []


def from_doc(rn: str, kind: str) -> tuple[dict, list]:
    text, err = C.dart_document(rn)
    if not text:
        return {"err": err[:60]}, []
    rows, corr = C.doc_tables(text)
    rows = corr + rows if corr else rows
    out, sample = {}, []
    if kind in ("doc_mezz", "doc_alloc"):
        names, sample = names_under_header(rows)
        if names:
            out["buyers"] = names
        lead = C.find_value(rows, r"대표주관회사|^주관회사", "text")
        if lead and not re.search(r"해당|없음|^-$", str(lead)):
            out["lead"] = split_firms(lead)[:6]
    if kind == "doc_treasury":
        b = C.find_value(rows, r"위탁투자중개업자", "text")
        if b and not re.search(r"해당|없음|^-$", str(b)):
            out["broker"] = "·".join(split_firms(b)[:3])
    return out, sample


def from_api(e: dict, kind: str) -> dict:
    ep = "bdRs.json" if kind == "bond" else "estkRs.json"
    d0 = C.parse_ymd(e["date"])
    today = C.now_kst().date()
    back = 40 if kind == "bond" else 150 if e.get("category") == "IPO 공모" else 15
    bgn, end = d0 - timedelta(days=back), min(today, d0 + timedelta(days=45))
    j = C.dart_get(ep, corp_code=e["corp_code"], bgn_de=C.ymd(bgn), end_de=C.ymd(end))
    groups = U.underwriter_groups(j)
    if not groups:
        return {"st": j.get("status")}
    rn = e["rcept_no"]
    if rn in groups:
        src = rn
    elif e.get("category") == "IPO 공모" or "증권신고서" in (e.get("report_nm") or ""):
        # 정정·발행조건확정 → 같은 건의 최초 신고서 (앞쪽에서 가장 가까운 것)
        src = max([r for r in groups if r <= rn and (d0 - C.parse_ymd(r[:8])).days <= back], default="")
    else:
        # 주요사항보고서 → 같은 거래의 증권신고서는 보통 같은 날~한 달 반 뒤 (앞 10일까지 허용, 가장 가까운 것)
        near = [r for r in groups if -10 <= (C.parse_ymd(r[:8]) - d0).days <= 45]
        src = min(near, key=lambda r: abs((C.parse_ymd(r[:8]) - d0).days), default="")
    if not src:   # 그래도 없으면 45일 안에서 가장 가까운 신고서
        near = [r for r in groups if abs((C.parse_ymd(r[:8]) - d0).days) <= 45]
        src = min(near, key=lambda r: abs((C.parse_ymd(r[:8]) - d0).days), default="")
    if not src:
        return {"st": "nomatch"}
    got = U.pick(groups[src])
    return {"lead": got["lead"], "under": (got["co"] + got["under"])[:6], "src": src}


def lookup(events: list[dict], store: dict, budget: int = MAX_CALLS, sample: list | None = None) -> int:
    calls = 0
    for e in events:
        rn = e["rcept_no"]
        if store.get(rn, {}).get("v") == VER:
            continue
        k = kind_of(e)
        if not k:
            continue
        if calls >= budget:
            break
        calls += 1
        try:
            if k.startswith("doc_"):
                info, smp = from_doc(rn, k)
            else:
                info, smp = from_api(e, k), []
                if not info.get("lead"):
                    calls += 1   # 사모 등 증권신고서가 없으면 원문에서 대상자·주관회사
                    info, smp = from_doc(rn, "doc_mezz")
        except (C.OutOfTime, C.DartError):
            raise
        except Exception as ex:  # noqa: BLE001
            info, smp = {"err": ex.__class__.__name__}, []
        store[rn] = {"v": VER, **info}
        if sample is not None:
            sample.append({"corp": e["corp_name"], "cat": e["category"], "rn": rn, "kind": k, "info": info, "rows": smp})
    return calls


def summary(info: dict | None) -> list[tuple[str, str]]:
    """메일 표시용 [(라벨, 값)]"""
    if not info:
        return []
    out = []
    if info.get("lead"):
        ld = disp(info["lead"])
        out.append(("대표주관", "·".join(ld[:2]) + (f" 외 {len(ld) - 2}" if len(ld) > 2 else "")))
    if info.get("under"):
        rest = [x for x in disp(info["under"]) if x not in disp(info.get("lead"))]
        if rest:
            out.append(("인수", "·".join(rest[:3]) + (f" 외 {len(rest) - 3}" if len(rest) > 3 else "")))
    if info.get("buyers"):
        b = disp(info["buyers"])
        out.append(("대상자", "·".join(b[:2]) + (f" 외 {len(b) - 2}" if len(b) > 2 else "")))
    if info.get("broker"):
        out.append(("위탁 증권사", "·".join(disp(info["broker"].split("·")))))
    return out


def main() -> int:
    if "--probe" not in sys.argv:
        return 0
    outp = Path(sys.argv[sys.argv.index("--probe") + 1])
    data = json.loads(C.OUT_PATH.read_text(encoding="utf-8"))
    ev = [e for e in data["events"] if e.get("type") == "유입" and not (e.get("detail") or {}).get("old")]
    ev.sort(key=lambda e: e["date"], reverse=True)
    pick, per = [], {}
    for e in ev:
        k = kind_of(e)
        amt = C.to_int((e.get("detail") or {}).get("amount")) or 0
        if k and amt >= 50 * 10**8 and per.get((k, e["category"]), 0) < 4:
            per[(k, e["category"])] = per.get((k, e["category"]), 0) + 1
            pick.append(e)
    sample = []
    lookup(pick, {}, 60, sample)
    outp.write_text(json.dumps(sample, ensure_ascii=False, indent=1), encoding="utf-8")
    C.log(f"probe {len(sample)}건 · 유형별 {per}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
