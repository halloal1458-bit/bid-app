"""공고 첨부파일(입찰공고문·과업지시서 등)을 내려받아 본문에서 참가자격을 읽어낸다.

지원 형식: HWPX, HWP(olefile 필요), PDF(pdftotext 필요), DOCX, TXT
판정 결과:
  license: True(건축사 참가 가능) / False(건축사 아닌 면허만) / None(찾지 못함)
  region : '전국' / '부산' 같은 지역명 / 'other:경남' (다른 지역 제한) / None(찾지 못함)
"""
import datetime
import io
import os
import re
import subprocess
import tempfile
import urllib.parse
import urllib.request
import zipfile
import zlib

MAX_BYTES = 15 * 1024 * 1024
DOC_HINTS = ("공고", "과업", "지시서", "제안요청", "입찰", "설명서", "시방", "규격")
SIDO_FULL = {
    "서울": "서울특별시", "부산": "부산광역시", "대구": "대구광역시", "인천": "인천광역시",
    "광주": "광주광역시", "대전": "대전광역시", "울산": "울산광역시", "세종": "세종특별자치시",
    "경기": "경기도", "강원": "강원", "충북": "충청북도", "충남": "충청남도", "전북": "전북",
    "전남": "전라남도", "경북": "경상북도", "경남": "경상남도", "제주": "제주",
}
OTHER_LICENSES = ("엔지니어링", "측량", "전력기술", "정보통신", "소방", "문화재", "학술연구", "건설기술용역",
                  "도시계획", "조경", "실내건축공사업", "환경영향")


# ---------------------------------------------------------------- 첨부 목록
def attachment_links(item, extra_rows=()):
    """목록 응답과 첨부파일 오퍼레이션 응답에서 (파일명, URL) 을 뽑는다."""
    out = []
    rows = [item, *extra_rows]
    for row in rows:
        urls = {k: v for k, v in row.items() if isinstance(v, str) and v.startswith("http")
                and ("url" in k.lower()) and not k.lower().startswith("bidntce")}
        for k, v in urls.items():
            num = re.findall(r"\d+$", k)
            name = ""
            for nk, nv in row.items():
                lk = nk.lower()
                if isinstance(nv, str) and ("filenm" in lk or "atchfilenm" in lk or "docnm" in lk):
                    if not num or nk.endswith(num[0]):
                        name = nv
                        break
            out.append((name or os.path.basename(urllib.parse.urlparse(v).path) or k, v))
    seen, res = set(), []
    # 공고문·과업지시서처럼 보이는 파일을 먼저
    out.sort(key=lambda x: 0 if any(h in x[0] for h in DOC_HINTS) else 1)
    for n, u in out:
        if u not in seen:
            seen.add(u)
            res.append((n, u))
    return res[:6]


# ---------------------------------------------------------------- 내려받기·글자 추출
def download(url, timeout=25):
    req = urllib.request.Request(url, headers={
        "User-Agent": "Mozilla/5.0 (busan-bid-bot)", "Referer": "https://www.g2b.go.kr/"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = r.read(MAX_BYTES + 1)
        cd = r.headers.get("Content-Disposition", "")
    if len(data) > MAX_BYTES:
        raise ValueError("파일이 너무 큼")
    m = re.search(r"filename\*?=(?:UTF-8'')?\"?([^\";]+)", cd)
    fname = urllib.parse.unquote(m.group(1)) if m else ""
    return data, fname


def sniff(data, name):
    n = name.lower()
    if data[:4] == b"%PDF" or n.endswith(".pdf"):
        return "pdf"
    if data[:8] == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1":
        return "hwp"
    if data[:2] == b"PK":
        try:
            names = zipfile.ZipFile(io.BytesIO(data)).namelist()
        except zipfile.BadZipFile:
            return "?"
        if any(x.startswith("Contents/section") for x in names):
            return "hwpx"
        if "word/document.xml" in names:
            return "docx"
        return "zip"
    if n.endswith(".txt"):
        return "txt"
    return "?"


def _xml_text(xml):
    xml = re.sub(r"<(hp:)?(p|br|lineBreak|w:p)\b[^>]*>", "\n", xml)
    return re.sub(r"<[^>]+>", "", xml)


def text_hwpx(data):
    z = zipfile.ZipFile(io.BytesIO(data))
    secs = sorted([n for n in z.namelist() if re.match(r"Contents/section\d+\.xml", n)],
                  key=lambda n: int(re.findall(r"\d+", n)[0]))
    return "\n".join(_xml_text(z.read(n).decode("utf-8", "replace")) for n in secs)


def text_docx(data):
    z = zipfile.ZipFile(io.BytesIO(data))
    return _xml_text(z.read("word/document.xml").decode("utf-8", "replace"))


def _hwp_para(rec):
    out, i, n = [], 0, len(rec) // 2
    while i < n:
        c = int.from_bytes(rec[2 * i:2 * i + 2], "little")
        if c < 32:
            if c in (10, 13):
                out.append("\n")
            if c in (0, 10, 13) or 24 <= c <= 31:
                i += 1
            else:
                i += 8  # 표·그림 같은 조판 부호는 8글자 크기
            continue
        out.append(chr(c))
        i += 1
    return "".join(out)


def text_hwp(data):
    import olefile  # GitHub 실행 환경에서 설치됨
    ole = olefile.OleFileIO(io.BytesIO(data))
    header = ole.openstream("FileHeader").read()
    compressed = bool(header[36] & 1)
    texts = []
    secs = sorted([e for e in ole.listdir() if e[0] == "BodyText"], key=lambda e: int(re.sub(r"\D", "", e[1]) or 0))
    for e in secs:
        raw = ole.openstream(e).read()
        if compressed:
            raw = zlib.decompress(raw, -15)
        i = 0
        while i + 4 <= len(raw):
            h = int.from_bytes(raw[i:i + 4], "little")
            tag, size = h & 0x3FF, (h >> 20) & 0xFFF
            i += 4
            if size == 0xFFF:
                size = int.from_bytes(raw[i:i + 4], "little")
                i += 4
            if tag == 67:  # 문단 글자
                texts.append(_hwp_para(raw[i:i + size]))
            i += size
    text = "\n".join(texts)
    if len(text.strip()) < 50 and ole.exists("PrvText"):  # 배포용 문서 등: 미리보기 글자라도
        text = ole.openstream("PrvText").read().decode("utf-16-le", "replace")
    return text


def text_pdf(data):
    with tempfile.NamedTemporaryFile(suffix=".pdf") as f:
        f.write(data)
        f.flush()
        r = subprocess.run(["pdftotext", "-layout", "-l", "15", f.name, "-"], capture_output=True, timeout=60)
    return r.stdout.decode("utf-8", "replace")


def extract_text(data, name):
    kind = sniff(data, name)
    fn = {"hwpx": text_hwpx, "hwp": text_hwp, "pdf": text_pdf, "docx": text_docx,
          "txt": lambda d: d.decode("utf-8", "replace")}.get(kind)
    return fn(data) if fn else ""


# ---------------------------------------------------------------- 참가자격 판정
def qualification_window(text):
    t = re.sub(r"[ \t　]+", " ", text)
    spots = [m.start() for m in re.finditer(r"(입찰\s*참가\s*자격|참가\s*자격|참가자격\s*요건|경쟁입찰\s*참가자격)", t)]
    if not spots:
        return ""
    return "\n".join(t[s:s + 1800] for s in spots[:3])


def judge(text, home="부산"):
    """본문에서 (license, region, 근거 문장) 판정."""
    win = qualification_window(text)
    scope = win or text[:20000]
    flat = re.sub(r"\s+", " ", scope)

    # 면허: 건축사
    lic = None
    if re.search(r"건축사\s*사무소|건축사법|건축사\s*업무\s*신고|업종\s*코드\s*[:：]?\s*4817|\(4817\)", flat):
        lic = True
    elif win and any(o in flat for o in OTHER_LICENSES):
        lic = False

    # 지역: '주된 영업소' 근처의 시·도
    region = None
    near = re.findall(r"[^.。]{0,60}(?:주된\s*영업소|본사|소재지|영업소\s*소재)[^.。]{0,60}", flat)
    hit_home, hit_other = False, None
    for s in near:
        for short, full in SIDO_FULL.items():
            if full in s or re.search(rf"{short}(광역시|특별시|도)?\s*(내|관내|에|소재)", s):
                if short == home:
                    hit_home = True
                elif not hit_other:
                    hit_other = short
    if hit_home:
        region = home
    elif hit_other:
        region = f"other:{hit_other}"
    elif win and re.search(r"지역\s*제한\s*(없음|없이)|전국", flat):
        region = "전국"
    elif win and near == []:
        region = "전국"  # 참가자격 조항이 있는데 지역 이야기가 없음

    m = re.search(r"[^.。]{0,40}건축사[^.。]{0,60}", flat)
    evidence = m.group(0).strip()[:110] if m else ""
    return lic, region, evidence


def check_documents(links, home="부산", log=print):
    """첨부들을 차례로 열어 판정. 처음으로 결론이 나는 파일 기준."""
    best = (None, None, "", "")
    for name, url in links:
        try:
            data, fname = download(url)
            text = extract_text(data, fname or name)
        except Exception as e:  # 다운로드·해석 실패는 다음 파일로
            log(f"    첨부 열기 실패 {name}: {str(e)[:80]}")
            continue
        if len(text.strip()) < 30:
            continue
        lic, region, ev = judge(text, home)
        log(f"    첨부 확인 {name[:40]}: 면허={lic} 지역={region}")
        if lic is not None or region is not None:
            cur = (lic if lic is not None else best[0], region if region is not None else best[1],
                   ev or best[2], name)
            best = cur
            if cur[0] is not None and cur[1] is not None:
                break
    return best  # (license, region, evidence, 파일명)


# ---------------------------------------------------------------- 설계공모 일정
SCHEDULE_KEYS = {
    "참가등록": r"참가\s*(?:등록|신청)",
    "질의": r"질의\s*(?:접수|응답|회신)?",
    "작품제출": r"(?:작품|설계\s*도서|공모안|설계안)\s*(?:제출|접수)",
    "발표": r"(?:당선작|심사\s*결과|결과)\s*(?:발표|공고|통보)",
}
_FULL = re.compile(r"(?:(20\d{2})|'(\d{2}))\s*[.\-/년]\s*(\d{1,2})\s*[.\-/월]\s*(\d{1,2})")
_SHORT = re.compile(r"(?<![\d.])(\d{1,2})\s*[.\-/월]\s*(\d{1,2})(?!\d)")


def _valid(y, m, d):
    try:
        return datetime.date(int(y), int(m), int(d))
    except ValueError:
        return None


def _dates_in(seg, year_hint):
    """구간 안의 날짜들(순서대로). '2026.12.2.~12.9.' 의 끝 날짜처럼 연도 없는 날짜는 앞 날짜의 연도를 이어받음."""
    out, year, pos = [], year_hint, 0
    while pos < len(seg):
        mf = _FULL.search(seg, pos)
        ms = _SHORT.search(seg, pos)
        m = min([x for x in (mf, ms) if x], key=lambda x: x.start(), default=None)
        if not m:
            break
        if m is mf:
            y = int(mf.group(1) or 2000 + int(mf.group(2)))
            dt = _valid(y, mf.group(3), mf.group(4))
            if dt:
                year = y
        else:
            # 짧은 날짜는 '~' 뒤(기간의 끝)이거나 앞에 연도가 이미 나온 경우만 인정
            before = seg[max(0, m.start() - 4):m.start()]
            dt = _valid(year, m.group(1), m.group(2)) if (year and ("~" in before or out)) else None
        if dt:
            out.append(dt)
        pos = m.end()
    return out


def extract_schedule(text, year_hint=None, after=""):
    """공고문에서 일정(기간이면 끝 날짜)을 뽑는다. 공고일 이전·1년 넘게 뒤 날짜는 버림."""
    flat = re.sub(r"\s+", " ", text)
    lo = None
    if after:
        try:
            lo = datetime.date.fromisoformat(after[:10]) - datetime.timedelta(days=1)
        except ValueError:
            lo = None
    starts = sorted(m.start() for pat in SCHEDULE_KEYS.values() for m in re.finditer(pat, flat))
    out = {}
    for key, pat in SCHEDULE_KEYS.items():
        for m in re.finditer(pat, flat):
            nxt = next((x for x in starts if x >= m.end()), len(flat))
            seg = flat[m.end():min(nxt, m.end() + 80)]
            ds = [d for d in _dates_in(seg, year_hint)
                  if (not lo or lo <= d <= lo + datetime.timedelta(days=400))]
            if ds:
                out[key] = ds[-1].isoformat()
                break
    return out


def schedule_from_documents(links, year_hint=None, log=print, after=""):
    for name, url in links:
        try:
            data, fname = download(url)
            text = extract_text(data, fname or name)
        except Exception as e:
            log(f"    공모 일정 읽기 실패 {name}: {str(e)[:60]}")
            continue
        sch = extract_schedule(text, year_hint, after)
        if sch:
            return sch
    return {}


# ---------------------------------------------------------------- 공고문 기한 문장 (해석하지 않고 원문 그대로)
_DEADLINE_LINE = re.compile(r"(기간|기한|마감|일시|까지)")
_HAS_DATE = re.compile(r"(20\d{2}\s*[.\-/년]\s*\d{1,2}\s*[.\-/월]\s*\d{1,2}|\d{1,2}\s*[.월]\s*\d{1,2}\s*[.일])")


def deadline_lines(text, limit=6):
    """공고문에서 날짜가 들어 있는 기한·일시 문장을 원문 그대로 뽑는다 (날짜를 해석하지 않음)."""
    out, head = [], ""
    for line in re.sub(r"[ \t\u3000]+", " ", text).splitlines():
        t = line.strip(" -·*※")
        if re.match(r"^\d{1,2}\s*[.)]\s*\S", t) and not _HAS_DATE.search(t) and len(t) <= 40:
            head = re.sub(r"^\d{1,2}\s*[.)]\s*", "", t)  # '4. 실적증명서 제출' 같은 항목 제목
            continue
        if 8 <= len(t) <= 160 and _DEADLINE_LINE.search(t) and _HAS_DATE.search(t):
            if head and re.match(r"^[가-하]\s*[.)]", t):
                t = f"[{head}] " + re.sub(r"^[가-하]\s*[.)]\s*", "", t)
            if t not in out:
                out.append(t)
        if len(out) >= limit:
            break
    return out


def deadline_lines_from_documents(links, log=print):
    for name, url in links:
        if "과업" in name or "지시서" in name:
            continue  # 공고문 우선
        try:
            data, fname = download(url)
            text = extract_text(data, fname or name)
        except Exception as e:
            log(f"    공고문 기한 읽기 실패 {name}: {str(e)[:60]}")
            continue
        lines = deadline_lines(text)
        if lines:
            return lines, name
    return [], ""
