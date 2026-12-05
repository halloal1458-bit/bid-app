"""처음 한 번: kakao.html 에서 받은 '인가 코드'를 토큰으로 바꿔 암호화 저장하고 시험 메시지를 보낸다."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import kakao  # noqa: E402


def app_url():
    repo = os.environ.get("GITHUB_REPOSITORY", "")
    owner, _, name = repo.partition("/")
    owner = owner.lower()
    if name.lower() == f"{owner}.github.io":
        return f"https://{owner}.github.io/"
    return f"https://{owner}.github.io/{name}/"


def main():
    code = os.environ.get("KAKAO_CODE", "").strip()
    rest = os.environ.get("KAKAO_REST_KEY", "").strip()
    secret = os.environ.get("KAKAO_CLIENT_SECRET", "").strip()
    pw = os.environ.get("TOKEN_PASSWORD", "").strip()
    missing = [n for n, v in (("KAKAO_REST_KEY", rest), ("TOKEN_PASSWORD", pw)) if not v]
    if missing:
        sys.exit(f"::error::GitHub Secrets 에 {', '.join(missing)} 를 먼저 등록하세요.")
    if not code:
        sys.exit("::error::인가 코드를 붙여넣지 않았습니다.")
    if "code=" in code:  # 주소 전체를 붙여넣은 경우
        code = code.split("code=", 1)[1].split("&", 1)[0]

    url = app_url()
    try:
        res = kakao.exchange_code(code, rest, secret, url + "kakao.html")
    except kakao.KakaoError as e:
        msg = str(e)
        hint = ""
        if "KOE320" in msg or "authorization code not found" in msg:
            hint = " → 코드는 한 번만, 몇 분 안에만 쓸 수 있습니다. kakao.html 에서 다시 받아 바로 실행하세요."
        elif "KOE010" in msg or "client" in msg.lower():
            hint = " → KAKAO_CLIENT_SECRET 값을 확인하세요(카카오 REST API 키 화면의 클라이언트 시크릿)."
        elif "KOE006" in msg or "redirect" in msg.lower():
            hint = f" → 카카오 리다이렉트 URI 에 {url}kakao.html 를 정확히 등록했는지 확인하세요."
        sys.exit(f"::error::토큰 발급 실패: {msg}{hint}")

    if "talk_message" not in res.get("scope", "talk_message"):
        print("::warning::'카카오톡 메시지 전송' 동의가 빠졌습니다. 동의항목 설정을 확인하세요.")
    kakao.save_token({"refresh_token": res["refresh_token"]}, pw)
    kakao.send_text(res["access_token"],
                    "[부산 건축 용역] 카카오톡 연결 완료!\n내일 아침부터 새 공고를 알려드립니다.", url)
    print("연결 완료. 카카오톡 '나와의 채팅'을 확인하세요.")


if __name__ == "__main__":
    main()
