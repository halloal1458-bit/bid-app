"""사정률 분석 → 공고별 추천 투찰금액.

사정률 = 예정가격 ÷ 기초금액 × 100
  (복수예비가격 15개 중 4개를 추첨한 평균이 예정가격. 그래서 매번 다르게 나옴)

추천금액 = 기초금액 × (가장 자주 나온 사정률) × 낙찰하한율, 원 단위 올림
  - 같은 수요기관 > 같은 공고기관 > 전체 용역 순으로 무게를 크게 주고, 최근 개찰일수록 무게를 더 줌
  - 예비가격 범위(±2% / ±3%)가 같은 공고끼리만 비교
적격심사처럼 '하한율 이상 최저가'로 가리는 공고에만 해당. 협상·설계공모는 금액보다 제안·작품 평가라 추천하지 않음.
"""
import glob
import json
import math
import os
from datetime import datetime, timedelta

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HIST_DIR = os.path.join(ROOT, "state", "history")
KEEP_DAYS = 180
BACKFILL_DAYS = 21   # 처음 실행 때 거꾸로 받아올 기간 (호출 한도 보호)
MAX_DAYS_PER_RUN = 21


def _num(v):
    try:
        return float(str(v).replace(",", ""))
    except (TypeError, ValueError):
        return 0.0


# ---------------------------------------------------------------- 이력 저장 (월별 파일)
def load_history():
    rows = []
    for p in sorted(glob.glob(os.path.join(HIST_DIR, "*.json"))):
        try:
            with open(p, encoding="utf-8") as f:
                rows.extend(json.load(f))
        except (OSError, json.JSONDecodeError):
            pass
    return rows  # [no, 'YYYY-MM-DD', 사정률, 공고기관, 수요기관, 범위(2/3)]


def save_history(rows, today):
    cutoff = (today - timedelta(days=KEEP_DAYS)).strftime("%Y-%m-%d")
    by_month = {}
    seen = set()
    for r in rows:
        if r[1] < cutoff or r[0] in seen:
            continue
        seen.add(r[0])
        by_month.setdefault(r[1][:7], []).append(r)
    os.makedirs(HIST_DIR, exist_ok=True)
    for p in glob.glob(os.path.join(HIST_DIR, "*.json")):
        if os.path.basename(p)[:7] not in by_month:
            os.remove(p)
    for month, rs in by_month.items():
        rs.sort(key=lambda r: (r[1], r[0]))
        path = os.path.join(HIST_DIR, f"{month}.json")
        new = json.dumps(rs, ensure_ascii=False, separators=(",", ":"))
        try:
            with open(path, encoding="utf-8") as f:
                if f.read() == new:
                    continue
        except FileNotFoundError:
            pass
        with open(path, "w", encoding="utf-8") as f:
            f.write(new)


def last_history_date(rows):
    return max((r[1] for r in rows), default=None)


def update_history(client, now, log=print):
    """낙찰정보서비스에서 최근 개찰된 용역의 예비가격 상세를 받아 사정률 이력에 추가."""
    rows = load_history()
    last = last_history_date(rows)
    today0 = now.replace(tzinfo=None, hour=0, minute=0, second=0, microsecond=0)
    start = datetime.strptime(last, "%Y-%m-%d") if last else today0 - timedelta(days=BACKFILL_DAYS)
    start = max(start, today0 - timedelta(days=BACKFILL_DAYS))
    end = min(today0, start + timedelta(days=MAX_DAYS_PER_RUN))  # 오늘 개찰분은 내일 받음
    added = 0
    known = {r[0] for r in rows}
    win_start = start
    while win_start < end:
        win_end = min(win_start + timedelta(hours=23, minutes=59), end)  # 하루 단위만 허용됨
        b, e = win_start.strftime("%Y%m%d0000"), win_end.strftime("%Y%m%d%H%M")
        # 1) 개찰결과 목록: 공고번호 → 기관
        inst = {}
        try:
            page = 1
            while page <= 5:
                items, total = client.call("getOpengResultListInfoServc", {
                    "inqryDiv": "1", "inqryBgnDt": b, "inqryEndDt": e, "numOfRows": "999", "pageNo": str(page)})
                for it in items:
                    inst[str(it.get("bidNtceNo", ""))] = (str(it.get("ntceInsttNm", "") or ""),
                                                          str(it.get("dminsttNm", "") or ""))
                if not items or page * 999 >= total:
                    break
                page += 1
        except Exception as ex:
            log(f"  ! 개찰결과 목록 실패 {b}: {ex}")
        # 2) 예비가격 상세 → 사정률
        grp = {}
        try:
            page = 1
            while page <= 20:
                items, total = client.call("getOpengResultListInfoServcPreparPcDetail", {
                    "inqryDiv": "1", "inqryBgnDt": b, "inqryEndDt": e, "numOfRows": "999", "pageNo": str(page)})
                for it in items:
                    key = "-".join(str(it.get(k, "")) for k in ("bidNtceNo", "bidNtceOrd", "bidClsfcNo", "rbidNo"))
                    g = grp.setdefault(key, {"no": str(it.get("bidNtceNo", "")), "plnprc": 0, "bssamt": 0,
                                             "pre": [], "dt": str(it.get("rlOpengDt", ""))})
                    g["plnprc"] = g["plnprc"] or _num(it.get("plnprc"))
                    g["bssamt"] = g["bssamt"] or _num(it.get("bssamt"))
                    if _num(it.get("bsisPlnprc")):
                        g["pre"].append(_num(it.get("bsisPlnprc")))
                if not items or page * 999 >= total:
                    break
                page += 1
        except Exception as ex:
            log(f"  ! 예비가격 상세 실패 {b}: {ex}")
        for key, g in grp.items():
            if not (g["plnprc"] and g["bssamt"]) or key in known:
                continue
            rate = g["plnprc"] / g["bssamt"] * 100
            if not 95 <= rate <= 105:
                continue
            spread = max((abs(p / g["bssamt"] - 1) * 100 for p in g["pre"]), default=2)
            rng = 2 if spread <= 2.05 else 3
            d = g["dt"][:10] if g["dt"][:4].isdigit() else win_end.strftime("%Y-%m-%d")
            d = d.replace("/", "-") if "-" in d or "/" in d else f"{d[:4]}-{d[4:6]}-{d[6:8]}"
            i, dm = inst.get(g["no"], ("", ""))
            rows.append([key, d, round(rate, 4), i, dm, rng])
            known.add(key)
            added += 1
        win_start = win_end + timedelta(minutes=1)
    save_history(rows, now.replace(tzinfo=None))
    log(f"사정률 이력: 새로 {added}건, 총 {len(rows)}건")
    return rows


# ---------------------------------------------------------------- 추천
NEGOTIATION_WORDS = ("협상", "설계공모", "공모", "2단계", "기술제안", "제안서")


def is_negotiation(rec):
    txt = " ".join(str(rec.get(k, "")) for k in ("title", "method", "award", "priceMethod"))
    return any(w in txt for w in NEGOTIATION_WORDS)


def is_price_bid(rec):
    """하한율 이상 최저가로 가리는(가격이 승부인) 공고인지."""
    if is_negotiation(rec):
        return False
    return "복수" in str(rec.get("priceMethod", "")) or rec.get("lwlt", 0) > 0 or rec.get("base", 0) > 0


def best_rate(history, org, demand, rng, today):
    pool = [r for r in history if len(r) >= 6 and r[5] == rng]
    n_dm = sum(1 for r in pool if demand and r[4] == demand)
    n_org = sum(1 for r in pool if org and r[3] == org)
    # 같은 기관 표본이 충분하면 그 기관 위주로, 아니면 전체 용역을 섞어서
    other_w = 0.05 if (n_dm >= 12 or n_org >= 12) else 1.0
    pts = []
    for r in pool:
        try:
            age = (today - datetime.strptime(r[1], "%Y-%m-%d")).days
        except ValueError:
            continue
        w = math.exp(-max(age, 0) / 75)
        if demand and r[4] == demand:
            w *= 2
        elif org and r[3] == org:
            w *= 1 if n_dm >= 12 else 2
        else:
            w *= other_w
        pts.append((r[2], w))
    if len(pts) < 15:
        return None, 0, 0
    same = max(n_dm, n_org)
    lo, hi = 100 - rng - 0.2, 100 + rng + 0.2
    bw = 0.12
    best, best_d = None, -1.0
    x = lo
    while x <= hi:
        dens = sum(w * math.exp(-0.5 * ((x - v) / bw) ** 2) for v, w in pts)
        if dens > best_d:
            best, best_d = x, dens
        x = round(x + 0.01, 2)
    return round(best, 2), same, len(pts)


def recommend(rec, history, today, default_lwlt):
    """rec 에 rec['bid'] = {amount, rate, lwlt, basis} 또는 {none: 이유} 를 채운다."""
    if is_negotiation(rec):
        rec["bid"] = {"none": "협상·공모 방식이라 금액보다 제안 평가가 승부"}
        return
    if not is_price_bid(rec):
        rec["bid"] = {"none": "낙찰 방식 정보 없음 — 공고 원문 확인"}
        return
    base = rec.get("base", 0)
    if not base:
        rec["bid"] = {"none": "기초금액 공개 전 (공개되면 다음 날 아침 계산)"}
        return
    rng = rec.get("range") or 2
    rate, same, n = best_rate(history, rec.get("org", ""), rec.get("demand", ""), rng, today)
    if rate is None:
        rec["bid"] = {"none": "사정률 이력이 아직 부족 (며칠 쌓이면 계산)"}
        return
    lwlt = rec.get("lwlt") or default_lwlt
    amount = math.ceil(base * rate / 100 * lwlt / 100)
    rec["bid"] = {
        "amount": amount, "rate": rate, "lwlt": lwlt, "same": same, "n": n,
        "lwltDefault": not rec.get("lwlt"),
    }
