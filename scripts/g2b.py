"""조달청 나라장터 입찰공고정보서비스 (공공데이터포털) 호출 도우미.

2026-11 개편으로 주소 뒤에 '02'가 붙은 새 서비스가 생겼고, 옛 주소도 한동안 같이 운영됩니다.
어느 쪽이 살아 있든 동작하도록 새 주소 → 옛 주소 순서로 자동으로 시도합니다.
"""
import json
import time
import urllib.error
import urllib.parse
import urllib.request
import re

# (기본 주소, 오퍼레이션 뒤에 붙일 글자)
BID_ENDPOINTS = [
    ("https://apis.data.go.kr/1230000/ad/BidPublicInfoService02", "02"),
    ("https://apis.data.go.kr/1230000/ad/BidPublicInfoService", ""),
    ("http://apis.data.go.kr/1230000/ad/BidPublicInfoService02", "02"),
    ("http://apis.data.go.kr/1230000/ad/BidPublicInfoService", ""),
]
ENDPOINTS = BID_ENDPOINTS

# 낙찰정보서비스 (2026-11 개편 대상 아님 — 혹시 바뀌면 02 주소도 시도)
SCSBID_ENDPOINTS = [
    ("https://apis.data.go.kr/1230000/as/ScsbidInfoService", ""),
    ("https://apis.data.go.kr/1230000/as/ScsbidInfoService02", "02"),
    ("http://apis.data.go.kr/1230000/as/ScsbidInfoService", ""),
]

NO_DATA_CODES = {"03"}
# 주소/오퍼레이션 문제라 다른 주소로 다시 시도해 볼 만한 경우
RETRY_OTHER_ENDPOINT = {"04", "12", "20", "99"}

ERROR_HELP = {
    "20": "이 API 활용신청이 안 되어 있거나 아직 승인 전입니다. 공공데이터포털 > 마이페이지 > 활용신청 현황을 확인하세요.",
    "22": "오늘 호출 한도를 넘었습니다. 내일 자동으로 다시 됩니다.",
    "30": "인증키가 등록되지 않았습니다. 키를 정확히 복사했는지, 발급 직후라면 1~2시간 뒤에 다시 시도하세요.",
    "31": "인증키 기한이 만료되었습니다. 공공데이터포털에서 연장 신청하세요.",
}


class ApiError(Exception):
    pass


class G2BClient:
    def __init__(self, service_key, endpoints=None, timeout=25):
        self.endpoints = endpoints or BID_ENDPOINTS
        self.fields = {}  # 오퍼레이션별 응답 필드 이름 (점검용)
        key = service_key.strip()
        # 'Encoding' 키(%가 들어간 것)든 'Decoding' 키든 둘 다 받아들임
        self.key_param = key if "%" in key else urllib.parse.quote(key, safe="")
        self.timeout = timeout
        self.preferred = 0  # 마지막으로 성공한 주소 번호
        self.calls = 0
        self.fails = {}  # 주소별 연속 연결 실패 횟수 (3번 연속이면 그 실행에서 잠시 건너뜀)

    def _get(self, url):
        last = None
        for attempt in range(2):
            try:
                req = urllib.request.Request(url, headers={"User-Agent": "busan-bid-bot/1.0"})
                with urllib.request.urlopen(req, timeout=self.timeout) as r:
                    return r.status, r.read().decode("utf-8", errors="replace")
            except urllib.error.HTTPError as e:
                body = e.read().decode("utf-8", errors="replace") if e.fp else ""
                if e.code in (404, 400, 401, 403):
                    return e.code, body
                last = e
            except Exception as e:  # 연결 시간초과 등
                last = e
            time.sleep(2)
        raise ConnectionError(str(last))

    @staticmethod
    def _parse(text):
        """JSON(정상) 또는 XML(오류 시)을 (코드, 메시지, items, totalCount)로 변환."""
        text = text.strip()
        if text.startswith("{"):
            data = json.loads(text)
            header, body = _find(data, "header"), _find(data, "body")
            code = str((header or {}).get("resultCode", "00"))
            msg = (header or {}).get("resultMsg", "")
            items, total = [], 0
            if isinstance(body, dict):
                total = int(body.get("totalCount") or 0)
                raw = body.get("items")
                if isinstance(raw, dict):
                    raw = raw.get("item", [])
                if isinstance(raw, dict):
                    raw = [raw]
                if isinstance(raw, list):
                    items = [x for x in raw if isinstance(x, dict)]
            return code, msg, items, total
        # XML 오류 응답
        code = _xml(text, "returnReasonCode") or _xml(text, "resultCode") or "99"
        msg = _xml(text, "returnAuthMsg") or _xml(text, "errMsg") or _xml(text, "resultMsg") or text[:200]
        return code, msg, [], 0

    def call(self, operation, params):
        """operation 예: 'getBidPblancListInfoServc'. 성공하면 (items, totalCount)."""
        eps = self.endpoints
        order = [self.preferred] + [i for i in range(len(eps)) if i != self.preferred]
        problems = []
        for idx in order:
            base, suffix = eps[idx]
            host = base.split("/1230000")[0]
            if self.fails.get(host, 0) >= 3 and len(order) > 1 and idx != order[-1]:
                continue
            q = dict(params)
            q.setdefault("type", "json")
            url = f"{base}/{operation}{suffix}?ServiceKey={self.key_param}&" + urllib.parse.urlencode(q)
            try:
                self.calls += 1
                status, text = self._get(url)
            except ConnectionError as e:
                problems.append(f"{base}: 연결 실패 ({e})")
                self.fails[host] = self.fails.get(host, 0) + 1
                continue
            if status == 404 or not text.strip():
                problems.append(f"{base}/{operation}{suffix}: 없음({status})")
                continue
            try:
                code, msg, items, total = self._parse(text)
            except Exception:
                problems.append(f"{base}: 응답 해석 실패 {text[:120]!r}")
                continue
            if code in ("00", "0", "000") or code in NO_DATA_CODES:
                self.fails[host] = 0
                self.preferred = idx
                if items and operation not in self.fields:
                    self.fields[operation] = sorted(items[0].keys())
                return items, total
            problems.append(f"{base}: [{code}] {msg}")
            if code in RETRY_OTHER_ENDPOINT:
                continue
            raise ApiError(f"[{code}] {msg} → {ERROR_HELP.get(code, '')}")
        hint = ""
        for c, h in ERROR_HELP.items():
            if any(f"[{c}]" in p for p in problems):
                hint = h
        raise ApiError(" / ".join(problems) + (f" → {hint}" if hint else ""))


def _find(obj, key):
    if isinstance(obj, dict):
        if key in obj:
            return obj[key]
        for v in obj.values():
            r = _find(v, key)
            if r is not None:
                return r
    return None


def _xml(text, tag):
    m = re.search(rf"<{tag}>(.*?)</{tag}>", text, re.S)
    return m.group(1).strip() if m else None
