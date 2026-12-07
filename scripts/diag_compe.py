import os, sys
sys.path.insert(0, "scripts")
from g2b import G2BClient
c = G2BClient(os.environ["DATA_GO_KR_KEY"])
no = "R26BK01876039"
for op, p in [("getBidPblancListInfoServc", {"inqryDiv": "2", "bidNtceNo": no}),
              ("getBidPblancListInfoServc", {"inqryDiv": "1", "inqryBgnDt": "202612030000", "inqryEndDt": "202612032359"})]:
    try:
        items, total = c.call(op, {**p, "numOfRows": "999", "pageNo": "1"})
        items = [i for i in items if i.get("bidNtceNo") == no]
        print("##", op, p.get("inqryDiv"), len(items))
        for it in items[:1]:
            for k, v in it.items():
                if v not in ("", None) and any(h in k.lower() for h in ("dt", "dsgn", "cmpt", "rgst", "date")):
                    print("  ", k, "=", v)
    except Exception as e:
        print("##", op, "ERR", e)
for op in ["getBidPblancListInfoDsgntCmptInfo", "getBidPblancListInfoServcDsgntCmpt", "getBidPblancListInfoDsgntCmpt", "getBidPblancListInfoEtcDsgntCmpt"]:
    try:
        items, _ = c.call(op, {"inqryDiv": "2", "bidNtceNo": no, "bidNtceOrd": "000", "numOfRows": "10", "pageNo": "1"})
        print("##", op, "OK", items[:2])
    except Exception as e:
        print("##", op, "ERR", str(e)[:120])
