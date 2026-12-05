"""카카오톡 '나에게 보내기' 도우미.

카카오 토큰(로그인 열쇠)은 state/kakao_token.enc 에 암호화해서 저장합니다.
암호는 GitHub Secrets 의 TOKEN_PASSWORD 이고, 저장소가 공개여도 이 값 없이는 풀 수 없습니다.
리프레시 토큰은 매일 갱신하면서 만료 1개월 전부터 카카오가 새 것을 내주므로 계속 이어집니다.
"""
import json
import os
import subprocess
import urllib.error
import urllib.parse
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOKEN_FILE = os.path.join(ROOT, "state", "kakao_token.enc")
TOKEN_URL = "https://kauth.kakao.com/oauth/token"
MEMO_URL = "https://kapi.kakao.com/v2/api/talk/memo/default/send"


class KakaoError(Exception):
    pass


def _openssl(args, data, password):
    env = dict(os.environ, KAKAO_TOKEN_PW=password)
    r = subprocess.run(
        ["openssl", "enc", "-aes-256-cbc", "-pbkdf2", "-iter", "200000", "-a", "-A", *args,
         "-pass", "env:KAKAO_TOKEN_PW"],
        input=data, capture_output=True, env=env,
    )
    if r.returncode != 0:
        raise KakaoError("토큰 암호를 풀 수 없습니다. TOKEN_PASSWORD 를 바꿨다면 카카오 연결을 다시 해주세요.")
    return r.stdout


def save_token(tok, password):
    os.makedirs(os.path.dirname(TOKEN_FILE), exist_ok=True)
    enc = _openssl(["-salt"], json.dumps(tok).encode(), password)
    with open(TOKEN_FILE, "wb") as f:
        f.write(enc + b"\n")


def load_token(password):
    if not os.path.exists(TOKEN_FILE):
        raise KakaoError("카카오 연결이 아직 안 되어 있습니다. 안내서의 '카카오 연결' 단계를 진행하세요.")
    with open(TOKEN_FILE, "rb") as f:
        return json.loads(_openssl(["-d"], f.read().strip(), password))


def _post(url, form, headers=None):
    data = urllib.parse.urlencode(form).encode()
    req = urllib.request.Request(url, data=data, headers={
        "Content-Type": "application/x-www-form-urlencoded;charset=utf-8", **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        body = e.read().decode(errors="replace")
        raise KakaoError(f"카카오 오류 {e.code}: {body[:300]}")


def _client_form(rest_key, client_secret):
    form = {"client_id": rest_key}
    if client_secret:
        form["client_secret"] = client_secret
    return form


def exchange_code(code, rest_key, client_secret, redirect_uri):
    form = {"grant_type": "authorization_code", "code": code.strip(), "redirect_uri": redirect_uri,
            **_client_form(rest_key, client_secret)}
    return _post(TOKEN_URL, form)


def get_access_token(rest_key, client_secret, password):
    """저장된 리프레시 토큰으로 새 액세스 토큰을 받는다. (토큰 파일이 바뀌면 True 반환)"""
    tok = load_token(password)
    form = {"grant_type": "refresh_token", "refresh_token": tok["refresh_token"],
            **_client_form(rest_key, client_secret)}
    res = _post(TOKEN_URL, form)
    changed = False
    if res.get("refresh_token") and res["refresh_token"] != tok["refresh_token"]:
        tok["refresh_token"] = res["refresh_token"]
        changed = True
    if changed:
        save_token(tok, password)
    return res["access_token"], changed


def send_text(access_token, text, link_url, button="공고 보기"):
    template = {
        "object_type": "text",
        "text": text[:200],
        "link": {"web_url": link_url, "mobile_web_url": link_url},
        "button_title": button,
    }
    res = _post(MEMO_URL, {"template_object": json.dumps(template, ensure_ascii=False)},
                {"Authorization": f"Bearer {access_token}"})
    if res.get("result_code") != 0:
        raise KakaoError(f"메시지 전송 실패: {res}")
