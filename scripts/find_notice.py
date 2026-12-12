"""점검용: 공고명으로 최근 공고 찾기 (용역·공사), 모든 날짜 필드 출력."""
import os, sys
from datetime import datetime, timedelta, timezone
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from g2b import G2BClient
c = G2BClient(os.environ["DATA_GO_KR_KEY"])
q = os.environ.get("Q", "화명")
now = datetime.now(timezone(timedelta(hours=9)))
for kind in ("Servc", "Cnstwk"):
    for w in range(9):
        e = now - timedelta(days=5 * w); b = e - timedelta(days=5) + timedelta(minutes=1)
        try:
            items, _ = c.call(f"getBidPblancListInfo{kind}PPSSrch", {"inqryDiv": "1", "inqryBgnDt": b.strftime("%Y%m%d0000"),
                              "inqryEndDt": e.strftime("%Y%m%d%H%M"), "bidNtceNm": q, "numOfRows": "100", "pageNo": "1"})
        except Exception as ex:
            print(kind, w, "ERR", ex); continue
        for it in items:
            print(f"\n## [{kind}] {it.get('bidNtceNo')}-{it.get('bidNtceOrd')} {it.get('bidNtceNm')} / {it.get('ntceKindNm')} / {it.get('sucsfbidMthdNm')}")
            print("   ", {k: v for k, v in it.items() if v and any(h in k for h in ("Dt", "dt")) })
            print("   ", {k: it.get(k) for k in ("indstrytyLmtYn", "prtcptLmtRgnNm", "dminsttNm", "bidNtceDtlUrl")})
