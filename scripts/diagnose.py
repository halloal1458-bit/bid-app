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
allr = t(c, "getBidPblancListInfoServc", rng)
no = (arch or allr or [{}])[0].get("bidNtceNo")
if no:
    one = {"inqryDiv": "2", "bidNtceNo": no}
    for op in ("getBidPblancListInfoPrtcptPsblRgn", "getBidPblancListInfoLicenseLimit", "getBidPblancListInfoServcBsisAmount",
               "getBidPblancListInfoEorderAtchFileInfo", "getBidPblancListInfoAtchFileInfo"):
        t(c, op, one)
t(s, "getOpengResultListInfoServc", wk)
pre = t(s, "getOpengResultListInfoServcPreparPcDetail", wk)
if pre:
    t(s, "getOpengResultListInfoOpengCompt", {"inqryDiv": "2", "bidNtceNo": pre[0]["bidNtceNo"]})
    t(s, "getOpengResultListInfoServcPreparPcDetail", {"inqryDiv": "2", "bidNtceNo": pre[0]["bidNtceNo"]})
print("\nAPI calls:", c.calls + s.calls)
