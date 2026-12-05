"""연결 점검: 각 오퍼레이션 응답 필드와 건수를 출력 (키 값은 출력하지 않음)."""
import os, sys, time
from datetime import datetime, timedelta, timezone
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from g2b import G2BClient, SCSBID_ENDPOINTS, ApiError

KST = timezone(timedelta(hours=9))
key = os.environ["DATA_GO_KR_KEY"]
c, s = G2BClient(key), G2BClient(key, SCSBID_ENDPOINTS)
now = datetime.now(KST)
rng = {"inqryDiv": "1", "inqryBgnDt": (now - timedelta(days=3)).strftime("%Y%m%d0000"), "inqryEndDt": now.strftime("%Y%m%d%H%M")}
wk = {"inqryDiv": "1", "inqryBgnDt": (now - timedelta(days=7)).strftime("%Y%m%d0000"), "inqryEndDt": now.strftime("%Y%m%d%H%M")}

def t(cl, op, p):
    t0 = time.time()
    try:
        items, total = cl.call(op, {**p, "numOfRows": p.get("numOfRows", "5"), "pageNo": "1"})
        print(f"\n## {op}  total={total}  ({time.time()-t0:.1f}s)")
        if items:
            print("keys:", sorted(items[0].keys()))
            show = {k: v for k, v in items[0].items() if v not in ("", None)}
            print("sample:", str(show)[:900])
        return items
    except ApiError as e:
        print(f"\n## {op}  ERROR {e}")
        return []

arch = t(c, "getBidPblancListInfoServcPPSSrch", {**rng, "indstrytyCd": "4817"})
it = arch[0] if arch else {}
print("ALLKEYS:", sorted(it.keys()))
print("RGN/LCNS fields:", {k: v for k, v in it.items() if any(h in k.lower() for h in ("rgn", "lcns", "indstryty", "prtcpt", "sucsf", "bssamt", "rsrvtn", "spec"))})
no, od = it.get("bidNtceNo"), it.get("bidNtceOrd", "000")
for op in ("getBidPblancListInfoPrtcptPsblRgn", "getBidPblancListInfoLicenseLimit", "getBidPblancListInfoAtchFileInfo", "getBidPblancListInfoServcBsisAmount"):
    for p in ({"inqryDiv": "2", "bidNtceNo": no, "bidNtceOrd": od}, {"inqryDiv": "2", "bidNtceNo": no, "bidNtceOrd": str(int(od))}, {"inqryDiv": "1", **rng}):
        r = t(c, op, p)
        if r: break
# download test
import urllib.request
u = it.get("ntceSpecDocUrl1")
if u:
    t0 = time.time()
    try:
        req = urllib.request.Request(u, headers={"User-Agent": "Mozilla/5.0", "Referer": "https://www.g2b.go.kr/"})
        with urllib.request.urlopen(req, timeout=20) as r:
            data = r.read(2000000)
            print("\nDOWNLOAD", r.status, r.headers.get("Content-Type"), r.headers.get("Content-Disposition"), len(data), data[:8], f"{time.time()-t0:.1f}s")
    except Exception as e:
        print("\nDOWNLOAD FAIL", e, f"{time.time()-t0:.1f}s")
d1 = {"inqryDiv": "1", "inqryBgnDt": (now - timedelta(days=1)).strftime("%Y%m%d0000"), "inqryEndDt": (now - timedelta(days=1)).strftime("%Y%m%d2359")}
t(s, "getOpengResultListInfoServc", d1)
pre = t(s, "getOpengResultListInfoServcPreparPcDetail", d1)
if pre:
    t(s, "getOpengResultListInfoOpengCompt", {"inqryDiv": "2", "bidNtceNo": pre[0]["bidNtceNo"]})
    t(s, "getOpengResultListInfoOpengCompt", {"bidNtceNo": pre[0]["bidNtceNo"], "bidNtceOrd": pre[0].get("bidNtceOrd", "000"), "bidClsfcNo": pre[0].get("bidClsfcNo", "0"), "rbidNo": pre[0].get("rbidNo", "0")})
print("\nAPI calls:", c.calls + s.calls)
