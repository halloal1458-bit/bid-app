"""점검: 공공데이터 API가 주는 첨부 공고문을 받아 날짜가 적힌 줄을 출력."""
import os, re, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from g2b import G2BClient
import docs_check
no = os.environ.get("NO", "R26BK01898795")
c = G2BClient(os.environ["DATA_GO_KR_KEY"])
rows, _ = c.call("getBidPblancListInfoServc", {"inqryDiv": "2", "bidNtceNo": no, "numOfRows": "10", "pageNo": "1"})
it = max(rows, key=lambda r: str(r.get("bidNtceOrd", "")))
for name, url in docs_check.attachment_links(it):
    if not name.endswith((".pdf", ".hwp", ".hwpx")) or "과업" in name:
        continue
    data, fname = docs_check.download(url)
    text = docs_check.extract_text(data, fname or name)
    print("\n#####", name, len(text))
    flat = re.sub(r"[ \t]+", " ", text)
    for line in flat.splitlines():
        if re.search(r"20\d\d|\d{1,2}\s*[.월]\s*\d{1,2}\s*[.일]|마감|기간|일시|제출|등록|개찰|재공고|변경", line) and line.strip():
            print("  ", line.strip()[:200])
