"""매일 아침 실행: 공고 수집 → 참가자격 확인(API → 첨부 공고문) → 추천 투찰금액 → 앱 데이터 → 카카오톡.

필요한 환경변수 (GitHub Secrets):
  DATA_GO_KR_KEY      공공데이터포털 인증키 (입찰공고정보서비스 + 낙찰정보서비스 둘 다 활용신청)
  KAKAO_REST_KEY / KAKAO_CLIENT_SECRET / TOKEN_PASSWORD   카카오 알림용
  APP_URL             앱 주소 (워크플로가 자동으로 넣음)
"""
import json
import os
import sys
import time
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from g2b import G2BClient, ApiError, SCSBID_ENDPOINTS  # noqa: E402
import docs_check  # noqa: E402
import kakao  # noqa: E402
import price  # noqa: E402
import push  # noqa: E402

KST = timezone(timedelta(hours=9))
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_FILE = os.path.join(ROOT, "docs", "data", "bids.json")
CHECKED_FILE = os.path.join(ROOT, "state", "checked.json")
STATUS_FILE = os.path.join(ROOT, "state", "last_run.json")
FIELDS_FILE = os.path.join(ROOT, "state", "api_fields.json")
ARCHITECT_CODE = "4817"  # 나라장터 업종코드: 건축사사무소

SIDO = ["서울", "부산", "대구", "인천", "광주", "대전", "울산", "세종", "경기", "강원",
        "충북", "충남", "충청", "전북", "전남", "전라", "경북", "경남", "경상", "제주"]
APP_NAME = "입찰전문요원"


def load_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def save_json(path, obj, compact=False):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=None if compact else 1,
                  separators=(",", ":") if compact else None)


def g(item, *keys):
    for k in keys:
        v = item.get(k)
        if v not in (None, ""):
            return str(v).strip()
    return ""


def to_num(s):
    try:
        return float(str(s).replace(",", "").replace("%", ""))
    except (TypeError, ValueError):
        return 0.0


def strings_from(items, key_hints):
    out = []
    for it in items:
        picked = [str(v) for k, v in it.items() if any(h in k.lower() for h in key_hints) and v]
        if not picked:
            picked = [str(v) for k, v in it.items()
                      if isinstance(v, str) and v and not k.lower().startswith(("bidntce", "rgstdt", "lmtsno"))]
        out.extend(p.strip() for p in picked if p.strip())
    return out


def parse_dt(s):
    s = (s or "").strip().replace("/", "-")
    for cut, fmt in ((19, "%Y-%m-%d %H:%M:%S"), (16, "%Y-%m-%d %H:%M"), (12, "%Y%m%d%H%M"), (10, "%Y-%m-%d")):
        try:
            return datetime.strptime(s[:cut], fmt).replace(tzinfo=KST)
        except ValueError:
            continue
    return None


# ---------------------------------------------------------------- 1. 공고 모으기
def fetch_pages(client, op, params, max_pages=40, log=print):
    out, page = [], 1
    while page <= max_pages:
        items, total = client.call(op, {**params, "numOfRows": "500", "pageNo": str(page)})
        out.extend(items)
        if not items or len(out) >= total:
            break
        page += 1
    log(f"  {op}{' ' + params.get('indstrytyCd', '') if params.get('indstrytyCd') else ''}: {len(out)}건")
    return out


def latest_by_no(rows):
    latest = {}
    for it in rows:
        no = g(it, "bidNtceNo")
        if not no:
            continue
        o = g(it, "bidNtceOrd") or "000"
        if no not in latest or o > (g(latest[no], "bidNtceOrd") or "000"):
            latest[no] = it
    return latest


def gather(client, cfg, now, log=print):
    days = max(1, min(7, int(cfg.get("조회_일수", 3))))
    rng = {"inqryDiv": "1", "inqryBgnDt": (now - timedelta(days=days)).strftime("%Y%m%d0000"),
           "inqryEndDt": now.strftime("%Y%m%d%H%M")}
    log(f"조회 기간: {rng['inqryBgnDt']} ~ {rng['inqryEndDt']}")
    # (가) 건축사사무소(4817) 업종제한 공고 — 공고명과 관계없이 전부
    arch = {}
    try:
        rows = fetch_pages(client, "getBidPblancListInfoServcPPSSrch", {**rng, "indstrytyCd": ARCHITECT_CODE}, log=log)
        arch = latest_by_no(rows)
    except ApiError as e:
        log(f"  ! 업종코드 조회 실패 (공고명 방식으로만 진행): {e}")
    # (나) 용역 전체 — 업종제한이 없는 공고는 공고명·면허·첨부로 판정
    allrows = latest_by_no(fetch_pages(client, "getBidPblancListInfoServc", rng, log=log))
    merged = dict(allrows)
    for no, it in arch.items():
        if no not in merged or (g(it, "bidNtceOrd") or "000") >= (g(merged[no], "bidNtceOrd") or "000"):
            merged[no] = it
    return merged, set(arch)


# ---------------------------------------------------------------- 2. 참가자격 확인
ALWAYS_EXCLUDE = ("건설사업관리", "안전점검", "정밀점검", "정밀안전", "안전진단")


def classify(title, cfg, licensed):
    # 건축사 면허 공고는 사용자가 지정한 핵심 제외어만, 그 외는 설정의 제외어 전체 적용
    words = [w for w in cfg["제외_키워드"] if w in ALWAYS_EXCLUDE] if licensed else cfg["제외_키워드"]
    if any(x in title for x in words):
        return None
    cats = [c for c, kws in cfg["업무_키워드"].items() if any(k in title for k in kws)]
    if not cats and licensed:
        cats = ["기타"]  # 건축사 면허 공고지만 설계·감리·연구 단어가 없는 것
    return cats or None


def api_region(client, no, ord_, item):
    try:
        rows, _ = client.call("getBidPblancListInfoPrtcptPsblRgn",
                              {"inqryDiv": "2", "bidNtceNo": no, "bidNtceOrd": ord_, "numOfRows": "100", "pageNo": "1"})
    except ApiError:
        names = [str(v) for k, v in item.items() if "rgn" in k.lower() and v and "yn" not in k.lower()]
        names = [n for n in names if any(s in n for s in SIDO)]
        return (names or None), False
    rows = [r for r in rows if not r.get("bidNtceOrd") or str(r.get("bidNtceOrd")) == ord_] or rows
    names = [n for n in strings_from(rows, ["rgn"]) if any(s in n for s in SIDO) or "전국" in n]
    return names, True


def api_license(client, no, ord_):
    try:
        rows, _ = client.call("getBidPblancListInfoLicenseLimit",
                              {"inqryDiv": "2", "bidNtceNo": no, "bidNtceOrd": ord_, "numOfRows": "100", "pageNo": "1"})
    except ApiError:
        return None
    rows = [r for r in rows if not r.get("bidNtceOrd") or str(r.get("bidNtceOrd")) == ord_] or rows
    return strings_from(rows, ["lcns", "indstryty", "permsn"])


DOC_BUDGET = {"left": 40}  # 한 번 실행에 첨부를 열어볼 공고 수 상한 (실행 시간·트래픽 보호)


def attachments(client, no, item, ord_="000"):
    extra = []
    has_spec = any(k.startswith("ntceSpecDocUrl") and v for k, v in item.items())
    for op in (() if has_spec else ("getBidPblancListInfoAtchFileInfo", "getBidPblancListInfoEorderAtchFileInfo")):
        try:
            rows, _ = client.call(op, {"inqryDiv": "2", "bidNtceNo": no, "bidNtceOrd": ord_, "numOfRows": "50", "pageNo": "1"})
            extra.extend(rows)
        except ApiError:
            pass
    return docs_check.attachment_links(item, extra)


def qualify(client, no, ord_, item, licensed, cfg, home, log=print):
    """→ dict(ok, region, regionNote, license, checks[], flags[], evidence, doc) 또는 None(제외)"""
    res = {"checks": [], "flags": [], "evidence": "", "doc": ""}
    if not licensed and not any(w in g(item, "bidNtceNm") for w in cfg.get("건축_단어", [])):
        return None  # 건축사 면허 공고도 아니고 공고명도 건축과 무관 → 조회 없이 제외
    # 지역
    names, region_known = api_region(client, no, ord_, item)
    region = None
    if names is not None:
        if not names or any("전국" in n for n in names):
            region = "전국"
        elif any(home in n for n in names):
            region = home
        else:
            return None  # 다른 지역 제한
        res["checks"].append("지역(나라장터)")
    # 면허
    lic = True if licensed else None
    lic_text = "건축사사무소(4817)" if licensed else ""
    if lic is None:
        lnames = api_license(client, no, ord_)
        if lnames:
            lic_text = " / ".join(sorted(set(lnames)))[:120]
            lic = any(k in lic_text for k in cfg["면허_키워드"]) or ARCHITECT_CODE in lic_text
            if not lic:
                return None  # 건축사 아닌 면허만
    if lic:
        res["checks"].append("면허(나라장터)")

    # 그래도 모르면 첨부 공고문·과업지시서 열어보기
    title = g(item, "bidNtceNm")
    building = any(w in title for w in cfg.get("건축_단어", []))
    if (lic is None or region is None) and (building or lic) and DOC_BUDGET["left"] > 0:
        DOC_BUDGET["left"] -= 1
        links = attachments(client, no, item, ord_)[:3]
        if links:
            d_lic, d_reg, ev, fname = docs_check.check_documents(links, home, log=log)
            if d_reg and d_reg.startswith("other:"):
                return None
            if lic is None and d_lic is False:
                return None
            if lic is None and d_lic:
                lic, lic_text = True, lic_text or "공고문: 건축사"
                res["checks"].append("면허(공고문)")
            if d_reg and (region is None or d_reg != "전국"):
                region = d_reg  # 공고문에 지역 조건이 적혀 있으면 그쪽을 따름
                res["checks"].append("지역(공고문)")
            res["evidence"], res["doc"] = ev, fname
    if lic is None:
        # 면허를 끝내 확인 못 했으면: 공고명이 건축 관련일 때만 '직접 확인' 표시로 남김
        if not building:
            return None
        res["flags"].append("자격 직접 확인")
    if region is None:
        region = "전국"
        res["flags"].append("지역 직접 확인")
    res.update(region=region, regionNote=", ".join(sorted(set(names or [])))[:60], license=lic_text)
    return res


# ---------------------------------------------------------------- 3. 기초금액·하한율
def price_info(client, no, item, ord_="000"):
    info = {
        "base": to_num(g(item, "bssamt")),
        "lwlt": to_num(g(item, "sucsfbidLwltRate")),
        "priceMethod": g(item, "prearngPrceDcsnMthdNm"),
        "range": 0,
    }
    if not info["base"]:
        try:
            rows, _ = client.call("getBidPblancListInfoServcBsisAmount",
                                  {"inqryDiv": "2", "bidNtceNo": no, "bidNtceOrd": ord_, "numOfRows": "10", "pageNo": "1"})
            for r in rows:
                info["base"] = info["base"] or to_num(r.get("bssamt"))
                for k, v in r.items():
                    if "rng" in k.lower() and "rate" in k.lower() and to_num(v):
                        info["range"] = max(info["range"], abs(to_num(v)))
        except ApiError:
            pass
    info["range"] = 3 if info["range"] >= 2.5 else 2
    return info


# ---------------------------------------------------------------- 4. 개찰결과
def opening_result(sclient, rec):
    no = rec["no"]
    q = {"inqryDiv": "2", "bidNtceNo": no, "bidNtceOrd": rec.get("ord", "000"), "numOfRows": "100", "pageNo": "1"}
    rows, _ = sclient.call("getOpengResultListInfoOpengCompt", q)
    rows = [r for r in rows if str(r.get("bidNtceNo", no)) == no]
    if not rows:
        return None
    def rank(r):
        try:
            return int(str(r.get("opengRank", "999")).strip() or 999)
        except ValueError:
            return 999
    rows.sort(key=rank)
    top = rows[0]
    res = {
        "winner": str(top.get("prcbdrNm", "")).strip(),
        "amount": int(to_num(top.get("bidprcAmt"))),
        "rate": round(to_num(top.get("bidprcrt")), 4),
        "bidders": len(rows),
        "note": str(top.get("rmrk", "")).strip()[:40],
    }
    try:
        pre, _ = sclient.call("getOpengResultListInfoServcPreparPcDetail", q)
        for r in pre:
            if to_num(r.get("plnprc")):
                res["plnprc"] = int(to_num(r.get("plnprc")))
                if to_num(r.get("bssamt")):
                    res["sajeong"] = round(to_num(r["plnprc"]) / to_num(r["bssamt"]) * 100, 4)
                break
    except ApiError:
        pass
    b = rec.get("bid") or {}
    if b.get("amount") and res.get("plnprc"):
        lower = res["plnprc"] * (b.get("lwlt") or 87.745) / 100
        if b["amount"] < lower:
            res["verdict"] = "추천가가 낙찰하한 미달"
        elif res["amount"] and b["amount"] < res["amount"]:
            res["verdict"] = "추천가가 낙찰가보다 낮고 하한 이상"
        elif res["amount"]:
            res["verdict"] = "추천가가 낙찰가보다 높음"
    return res if (res["winner"] or res["amount"]) else None


# ---------------------------------------------------------------- 날짜 (나라장터 원본만 사용)
def is_compe_item(it):
    """설계공모 여부: 나라장터 낙찰방법이 '설계공모-…' 인 공고만. ('설계공모 운영 위탁 용역' 같은 일반 용역 제외)"""
    return g(it, "sucsfbidMthdNm").startswith("설계공모")


def official_dates(it):
    compe = is_compe_item(it)
    d = {
        "compe": compe,
        "award": g(it, "sucsfbidMthdNm"),
        "kind": g(it, "ntceKindNm"),
        "begin": g(it, "bidBeginDt"),             # 입찰서 접수 시작
        "close": g(it, "bidClseDt"),              # 입찰서 접수 마감
        "qualClose": g(it, "bidQlfctRgstDt"),     # 입찰참가자격 등록 마감
        "open": g(it, "opengDt"),                 # 개찰 (설계공모는 작품 개봉)
    }
    joint = g(it, "cmmnSpldmdAgrmntClseDt")
    if compe:
        # 설계공모: 나라장터 '참가등록마감일시'. 단, 개찰(작품 개봉)보다 늦으면 참가등록일 수 없으므로 쓰지 않음
        jd, od = parse_dt(joint), parse_dt(d["open"])
        d["rgstClose"] = joint if (jd and (not od or jd <= od)) else ""
    else:
        d["jointClose"] = joint                   # 일반 용역: 공동수급협정서 제출 마감
    return d


def refresh_official(client, by_no, now, today, skip, log=print):
    """저장된 공고를 매일 나라장터 원본으로 다시 확인: 날짜 변경·정정·취소를 반영."""
    n, failed = 0, []
    for rec in by_no.values():
        if rec["no"] in skip or rec.get("cancelled"):
            continue
        last = max([d for d in (parse_dt(rec.get(k, "")) for k in ("close", "open", "rgstClose", "qualClose")) if d] or [now])
        if last < now - timedelta(days=14):
            continue  # 2주 넘게 지난 공고만 건너뜀 (마감 연장·재공고도 잡기 위해 넉넉히)
        rows = None
        for attempt in range(3):  # 일시적인 연결 끊김은 잠깐 쉬었다가 다시
            try:
                rows, _ = client.call("getBidPblancListInfoServc", {"inqryDiv": "2", "bidNtceNo": rec["no"],
                                                                    "numOfRows": "20", "pageNo": "1"})
                break
            except ApiError as e:
                err = e
                time.sleep(10 * (attempt + 1))
        if rows is None:
            log(f"  ! 원본 재확인 실패 {rec['no']}: {err}")
            rec["verifyFailed"] = today
            failed.append(rec["no"])
            continue
        rec.pop("verifyFailed", None)
        rec["verified"] = now.strftime("%Y-%m-%d %H:%M")
        rows = [r for r in rows if str(r.get("bidNtceNo", "")) == rec["no"]]
        if not rows:
            continue
        row = max(rows, key=lambda r: str(r.get("bidNtceOrd", "")))
        n += 1
        before = {k: rec.get(k, "") for k in ("close", "qualClose", "rgstClose", "open", "ord")}
        rec.update(official_dates(row))
        if not rec["compe"]:
            rec.pop("rgstClose", None)
            rec.pop("schedule", None)
        new_ord = str(row.get("bidNtceOrd", rec["ord"]))
        if new_ord != rec["ord"]:
            rec["ord"], rec["id"] = new_ord, f"{rec['no']}-{new_ord}"
            rec["title"] = g(row, "bidNtceNm") or rec["title"]
            rec["url"] = g(row, "bidNtceDtlUrl") or rec.get("url", "")
        if "취소" in rec["kind"]:
            rec["cancelled"] = True
        after = {k: rec.get(k, "") for k in before}
        if any(before[k] and before[k] != after[k] for k in before):
            rec["changed"] = today  # 이미 있던 날짜·차수가 바뀐 경우만 '변경'으로 표시
            log(f"  ~ 변경 반영 {rec['title'][:30]}: " + ", ".join(f"{k} {before[k] or '-'}→{after[k] or '-'}" for k in before if before[k] != after[k]))
    log(f"원본 재확인: {n}건 성공, {len(failed)}건 실패")
    return failed


# ---------------------------------------------------------------- 메인
def build_record(it, cats, q, pinfo):
    no, ord_ = g(it, "bidNtceNo"), g(it, "bidNtceOrd") or "000"
    return {
        "id": f"{no}-{ord_}", "no": no, "ord": ord_,
        "title": g(it, "bidNtceNm"), "org": g(it, "ntceInsttNm"), "demand": g(it, "dminsttNm"),
        "cats": cats, "region": q["region"], "regionNote": q["regionNote"],
        "license": q["license"], "checks": q["checks"], "flags": q["flags"],
        "evidence": q["evidence"], "doc": q["doc"],
        "kind": g(it, "ntceKindNm"), "posted": g(it, "bidNtceDt", "rgstDt"),
        "close": g(it, "bidClseDt"), "open": g(it, "opengDt"),
        "price": int(to_num(g(it, "presmptPrce"))), "budget": int(to_num(g(it, "asignBdgtAmt"))),
        "method": g(it, "cntrctCnclsMthdNm"), "award": g(it, "sucsfbidMthdNm"),
        "url": g(it, "bidNtceDtlUrl", "bidNtceUrl"),
        **official_dates(it),
        **pinfo,
    }


def run(now=None, client=None, sclient=None, notify=None, log=print):
    if notify is None:
        notify = os.environ.get("NOTIFY", "true").lower() != "false"
    now = now or datetime.now(KST)
    today = now.strftime("%Y-%m-%d")
    cfg = load_json(os.path.join(ROOT, "config.json"), {})
    key = os.environ.get("DATA_GO_KR_KEY", "").strip()
    if client is None:
        if not key:
            log("DATA_GO_KR_KEY 가 아직 등록되지 않아 수집을 건너뜁니다.")
            return {"ok": True, "skipped": True}
        client = G2BClient(key)
        sclient = G2BClient(key, SCSBID_ENDPOINTS)

    store = load_json(DATA_FILE, {"items": []})
    by_no = {x["no"]: x for x in store.get("items", [])}
    checked = load_json(CHECKED_FILE, {})
    home = cfg.get("우리_지역", "부산")

    latest, arch_nos = gather(client, cfg, now, log)
    new_items, cand = [], 0
    for no, it in latest.items():
        title, ord_ = g(it, "bidNtceNm"), g(it, "bidNtceOrd") or "000"
        k = f"{no}-{ord_}"
        old = by_no.get(no)
        if "취소" in g(it, "ntceKindNm"):
            if old:
                old["cancelled"] = True
            continue
        cats = classify(title, cfg, no in arch_nos)
        if not cats:
            continue
        cand += 1
        if old and old["ord"] == ord_:
            continue
        if k in checked:
            continue
        q = qualify(client, no, ord_, it, no in arch_nos, cfg, home, log)
        if q is None:
            checked[k] = today
            continue
        rec = build_record(it, cats, q, price_info(client, no, it, ord_))
        if rec["compe"]:
            try:
                rec["schedule"] = docs_check.schedule_from_documents(
                    attachments(client, no, it, ord_)[:3], now.year, log, after=rec.get("posted", "")[:10])
                rec["schedVer"] = 2
            except Exception as e:
                log(f"  ! 공모 일정 추출 실패: {e}")
        if old:
            rec["firstSeen"], rec["changed"] = old.get("firstSeen", today), today
            if old.get("schedule") and not rec.get("schedule"):
                rec["schedule"] = old["schedule"]
        else:
            rec["firstSeen"] = today
            new_items.append(rec)
        by_no[no] = rec
        log(f"  + [{','.join(cats)}|{rec['region']}|{'/'.join(rec['checks']) or '확인필요'}] {title}")

    # 제외 기준이 바뀌었을 수 있으니 저장된 공고도 다시 거름
    for no in list(by_no):
        rec = by_no[no]
        if not classify(rec.get("title", ""), cfg, str(rec.get("license", "")).startswith("건축사사무소(4817)")):
            log(f"  - 제외 기준으로 정리: {rec.get('title', '')[:40]}")
            del by_no[no]

    # 저장된 모든 진행 중 공고를 나라장터 원본으로 재확인 (마감일 변경·정정·취소)
    verify_failed = refresh_official(client, by_no, now, today, {x["no"] for x in new_items}, log)

    # 설계공모 일정(작품제출 등)은 공고문에서 다시 읽기 — 개선된 해석기로 한 번 더
    for rec in by_no.values():
        if rec.get("compe") and rec.get("schedVer") != 2 and not rec.get("cancelled"):
            try:
                rec["schedule"] = docs_check.schedule_from_documents(
                    attachments(client, rec["no"], {}, rec.get("ord", "000"))[:3],
                    year_hint=now.year, log=log, after=rec.get("posted", "")[:10])
                rec["schedVer"] = 2
            except Exception as e:
                log(f"  ! 공모 일정 재해석 실패: {e}")

    # 공고문에 적힌 기한 문장(실적증명서 제출기한 등)을 원문 그대로 붙임 — 진행 중 공고만, 한 번씩
    budget = 40
    for rec in by_no.values():
        if budget <= 0:
            break
        if (rec.get("docLinesVer") == 2 and rec.get("docLinesOrd") == rec.get("ord")) or rec.get("cancelled") or not is_open(rec, now):
            continue
        budget -= 1
        try:
            rows, _ = client.call("getBidPblancListInfoServc", {"inqryDiv": "2", "bidNtceNo": rec["no"], "numOfRows": "20", "pageNo": "1"})
            rows = [r for r in rows if str(r.get("bidNtceNo")) == rec["no"]]
            row = max(rows, key=lambda r: str(r.get("bidNtceOrd", ""))) if rows else {}
            links = attachments(client, rec["no"], row, rec.get("ord", "000"))
            rec["docLines"], rec["docLinesFile"] = docs_check.deadline_lines_from_documents(links[:4], log)
            rec["docLinesVer"], rec["docLinesOrd"] = 2, rec.get("ord")
        except Exception as e:
            log(f"  ! 공고문 기한 읽기 실패 {rec['no']}: {e}")

    # 진행 중인데 기초금액이 아직 없는 공고는 다시 확인
    for rec in by_no.values():
        d = parse_dt(rec.get("close", ""))
        if not rec.get("base") and not rec.get("cancelled") and d and d > now:
            if price.is_price_bid(rec):
                pi = price_info(client, rec["no"], {}, rec.get("ord", "000"))
                if pi["base"]:
                    rec["base"], rec["range"] = pi["base"], pi["range"]

    # 사정률 이력 → 추천 금액
    history = []
    if sclient is not None:
        try:
            history = price.update_history(sclient, now, log)
        except Exception as e:
            log(f"  ! 사정률 이력 갱신 실패: {e}")
            history = price.load_history()
    default_lwlt = float(cfg.get("기본_낙찰하한율", 87.745))
    for rec in by_no.values():
        closed = (parse_dt(rec.get("close", "")) or now) <= now
        if closed and rec.get("bid"):
            continue  # 마감된 공고의 추천금액은 그대로 둠 (개찰결과와 비교용)
        price.recommend(rec, history, now.replace(tzinfo=None), default_lwlt)

    # 개찰결과: 개찰일이 지난 공고의 1순위·예정가격을 붙임
    if sclient is not None:
        for rec in by_no.values():
            od = parse_dt(rec.get("open", "")) or parse_dt(rec.get("close", ""))
            if rec.get("result") or rec.get("cancelled") or not od or od > now or (now - od).days > 30:
                continue
            try:
                res = opening_result(sclient, rec)
                if res:
                    rec["result"] = res
                    log(f"  = 개찰결과 {rec['title'][:30]}: {res.get('winner', '-')}")
            except Exception as e:
                log(f"  ! 개찰결과 조회 실패 {rec['no']}: {e}")

    # 정리·저장
    cutoff = now - timedelta(days=int(cfg.get("보관_일수", 45)))
    items = [x for x in by_no.values()
             if not ((parse_dt(x.get("close", "")) or parse_dt(x.get("posted", "")) or now) < cutoff)]
    items.sort(key=lambda x: x.get("posted", ""), reverse=True)
    checked = {k: v for k, v in checked.items() if v >= (now - timedelta(days=14)).strftime("%Y-%m-%d")}
    save_json(DATA_FILE, {"app": APP_NAME, "updated": now.strftime("%Y-%m-%d %H:%M"), "runDate": today,
                          "newCount": len(new_items), "historyCount": len(history), "items": items})
    save_json(CHECKED_FILE, checked)
    fields = {**client.fields, **(sclient.fields if sclient else {})}
    if fields:
        save_json(FIELDS_FILE, fields)
    log(f"결과: 후보 {cand}건 → 새로 포함 {len(new_items)}건 (API 호출 {client.calls + (sclient.calls if sclient else 0)}회)")

    result = {"ok": True, "new": len(new_items), "kakao": None, "push": None,
              "verifyFailed": len(verify_failed)}
    if notify:
        result["kakao"] = notify_kakao(new_items, items, cfg, now, log)
        result["push"] = notify_push(new_items, items, cfg, now, log)
    save_json(STATUS_FILE, {"time": now.strftime("%Y-%m-%d %H:%M"), **result})
    return result


# ---------------------------------------------------------------- 카카오톡
DEADLINE_LABEL = {"rgstClose": "참가등록마감", "qualClose": "자격등록마감", "close": "입찰마감"}


def next_deadline(x, now, with_label=False):
    """가장 가까운 '앞으로의' 공식 마감(나라장터 값만): 설계공모=참가등록마감, 일반=참가자격등록·입찰서 마감."""
    keys = ("rgstClose",) if x.get("compe") else ("qualClose", "close")
    ds = sorted((d, k) for d, k in ((parse_dt(x.get(k, "")), k) for k in keys) if d and d >= now)
    if not ds:
        return (None, "") if with_label else None
    return (ds[0][0], DEADLINE_LABEL[ds[0][1]]) if with_label else ds[0][0]


WEEK = "월화수목금토일"


def main_deadline_text(x, now):
    """알림용 대표 마감: 일반=입찰서 제출마감, 설계공모=참가등록마감. 날짜·시각을 함께 씀."""
    key, label = ("rgstClose", "참가등록") if x.get("compe") else ("close", "입찰마감")
    d = parse_dt(x.get(key, ""))
    if not d:
        return "마감일 원문확인"
    return f"{label} {d.month}/{d.day}({WEEK[d.weekday()]}) {d:%H:%M}"


def is_open(x, now):
    """아직 진행 중인지: 공식 마감이 남았거나, 마감 정보가 없으면 개찰일 기준."""
    if x.get("cancelled"):
        return False
    if next_deadline(x, now):
        return True
    end = parse_dt(x.get("open", "")) or parse_dt(x.get("close", ""))
    return bool(end and end >= now)


def dday(close, now):
    d = parse_dt(close)
    if not d:
        return ""
    n = (d.date() - now.date()).days
    return "D-day" if n == 0 else (f"D-{n}" if n > 0 else "마감")


def won(n):
    return f"{n:,}원"


def make_message(new_items, all_items, now):
    md = f"{now.month}/{now.day}"
    open_items = [x for x in all_items if is_open(x, now)]
    soon = [x for x in open_items if next_deadline(x, now) and (next_deadline(x, now).date() - now.date()).days <= 2]
    head = f"[{APP_NAME}] {md}"
    if not new_items:
        text = f"{head}\n새 공고 없음 · 진행 중 {len(open_items)}건"
        if soon:
            text += f"\n마감 임박 {len(soon)}건"
            b = soon[0].get("bid", {})
            if b.get("amount"):
                text += f"\n• {soon[0]['title'][:20]}… 추천 {won(b['amount'])}"
        return text[:200]
    lines = [f"{head} 새 공고 {len(new_items)}건"]
    shown = 0
    for x in new_items[:5]:
        tag = "전국" if x["region"] == "전국" else x["region"]
        t = x["title"] if len(x["title"]) <= 22 else x["title"][:21] + "…"
        line = f"• [{tag}] {t} {main_deadline_text(x, now)}"
        if len("\n".join(lines + [line])) > 180:
            break
        lines.append(line)
        shown += 1
    if len(new_items) > shown:
        lines.append(f"외 {len(new_items) - shown}건")
    if soon and len("\n".join(lines)) < 185:
        lines.append(f"마감 임박 {len(soon)}건")
    return "\n".join(lines)[:200]


def notify_kakao(new_items, all_items, cfg, now, log=print):
    if not new_items and not cfg.get("새공고_없을때도_알림", True):
        return "skip"
    rest = os.environ.get("KAKAO_REST_KEY", "").strip()
    pw = os.environ.get("TOKEN_PASSWORD", "").strip()
    if not rest or not pw:
        log("카카오 설정이 없어 알림을 건너뜁니다.")
        return "not-configured"
    text = make_message(new_items, all_items, now)
    log("카카오 메시지:\n" + text)
    try:
        token, _ = kakao.get_access_token(rest, os.environ.get("KAKAO_CLIENT_SECRET", "").strip(), pw)
        kakao.send_text(token, text, os.environ.get("APP_URL", "https://github.com"))
        log("카카오톡 전송 완료")
        return "sent"
    except Exception as e:
        log(f"::error::카카오톡 전송 실패: {e}")
        return f"failed: {e}"


def notify_push(new_items, all_items, cfg, now, log=print):
    topic = os.environ.get("NTFY_TOPIC", "").strip()
    if not topic:
        log("NTFY_TOPIC 이 없어 안드로이드 푸시를 건너뜁니다.")
        return "not-configured"
    if not new_items and not cfg.get("새공고_없을때도_알림", True):
        return "skip"
    open_items = [x for x in all_items if is_open(x, now)]
    for x in open_items:
        nd, label = next_deadline(x, now, with_label=True)
        x["_deadline"] = nd.strftime("%Y-%m-%d %H:%M") if nd else ""
        x["_deadlineLabel"] = label
    try:
        push.send_all(topic, new_items, open_items, os.environ.get("APP_URL", "https://github.com"),
                      lambda c: dday(c, now), APP_NAME)
        log("안드로이드 푸시 전송 완료")
        return "sent"
    except Exception as e:
        log(f"::error::안드로이드 푸시 실패: {e}")
        return f"failed: {e}"


def check_status():
    st = load_json(STATUS_FILE, {})
    if not st.get("ok", True):
        print(f"::error::수집 실패: {st.get('error')}")
        sys.exit(1)
    bad = [st[k] for k in ("kakao", "push") if str(st.get(k, "")).startswith("failed")]
    if st.get("verifyFailed"):
        bad.append(f"나라장터 원본 재확인 실패 {st['verifyFailed']}건 (해당 공고는 앱에 '재확인 실패'로 표시됨)")
    if bad:
        print("::error::" + " / ".join(bad))
        sys.exit(1)
    print("이상 없음")


if __name__ == "__main__":
    if "--check" in sys.argv:
        check_status()
        sys.exit(0)
    try:
        run()
    except ApiError as e:
        print(f"::error::나라장터 API 오류: {e}")
        save_json(STATUS_FILE, {"time": datetime.now(KST).strftime("%Y-%m-%d %H:%M"), "ok": False, "error": str(e)})
