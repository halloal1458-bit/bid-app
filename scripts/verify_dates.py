"""점검용: 앱에 저장된 공고마다 나라장터 원본을 다시 조회해서 날짜를 대조 (키 값은 출력 안 함)."""
import json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from g2b import G2BClient
c = G2BClient(os.environ["DATA_GO_KR_KEY"])
d = json.load(open("docs/data/bids.json", encoding="utf-8"))
F = ["ntceKindNm", "bidNtceOrd", "bidBeginDt", "bidClseDt", "bidQlfctRgstDt", "cmmnSpldmdAgrmntClseDt", "opengDt", "dsgntCmptYn", "arsltCmptYn", "cntrctCnclsMthdNm", "sucsfbidMthdNm"]
for x in d["items"]:
    rows, _ = c.call("getBidPblancListInfoServc", {"inqryDiv": "2", "bidNtceNo": x["no"], "numOfRows": "20", "pageNo": "1"})
    rows.sort(key=lambda r: str(r.get("bidNtceOrd", "")))
    r = rows[-1] if rows else {}
    print("\n##", x["no"], x["ord"], x["title"][:40], "| 저장:", "close=", x.get("close"), "rgst=", x.get("rgstClose"), "open=", x.get("open"), "sched=", x.get("schedule"))
    print("   원본(차수 %d개):" % len(rows), {k: r.get(k) for k in F if r.get(k) not in (None, "")})
