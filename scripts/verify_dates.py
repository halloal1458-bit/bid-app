"""점검용: 앱에 저장된 공고 날짜를 나라장터 원본과 한 건씩 대조해서 불일치만 출력."""
import json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from g2b import G2BClient
from collect import official_dates
c = G2BClient(os.environ["DATA_GO_KR_KEY"])
d = json.load(open("docs/data/bids.json", encoding="utf-8"))
bad = 0
for x in d["items"]:
    rows, _ = c.call("getBidPblancListInfoServc", {"inqryDiv": "2", "bidNtceNo": x["no"], "numOfRows": "20", "pageNo": "1"})
    rows = [r for r in rows if r.get("bidNtceNo") == x["no"]]
    if not rows:
        print("!! 원본 없음", x["no"], x["title"][:30]); bad += 1; continue
    r = max(rows, key=lambda r: str(r.get("bidNtceOrd", "")))
    o = official_dates(r)
    diffs = []
    for k in ("close", "qualClose", "open", "rgstClose", "compe"):
        if (x.get(k) or "") != (o.get(k) or ""):
            diffs.append(f"{k}: 앱={x.get(k)!r} 원본={o.get(k)!r}")
    if str(r.get("bidNtceOrd")) != x["ord"]:
        diffs.append(f"차수: 앱={x['ord']} 원본={r.get('bidNtceOrd')}")
    if ("취소" in o["kind"]) != bool(x.get("cancelled")):
        diffs.append(f"취소: 앱={x.get('cancelled')} 원본={o['kind']}")
    if diffs:
        bad += 1
        print("!!", x["no"], x["title"][:30], "|", "; ".join(diffs))
print(f"\n대조 결과: {len(d['items'])}건 중 불일치 {bad}건")
