"""안드로이드 푸시 알림 (ntfy).

휴대폰에 'ntfy' 앱(Play 스토어, 무료)을 깔고, GitHub Secrets 의 NTFY_TOPIC 과 같은 이름을 구독하면
매일 아침 공고마다 푸시가 옵니다. 서버를 따로 둘 필요가 없습니다.
"""
import json
import os
import urllib.error
import urllib.request

SERVER = os.environ.get("NTFY_SERVER", "https://ntfy.sh").rstrip("/")
MAX_EACH = 8  # 새 공고 개별 알림 최대 개수


class PushError(Exception):
    pass


def publish(topic, title, message, click=None, tags=None, priority=3, actions=None, icon=None):
    body = {"topic": topic, "title": title[:250], "message": message[:3500], "priority": priority}
    if click:
        body["click"] = click
    if tags:
        body["tags"] = tags
    if actions:
        body["actions"] = actions[:3]
    if icon:
        body["icon"] = icon
    req = urllib.request.Request(SERVER + "/", data=json.dumps(body, ensure_ascii=False).encode(),
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            r.read()
    except urllib.error.HTTPError as e:
        raise PushError(f"ntfy 오류 {e.code}: {e.read().decode(errors='replace')[:200]}")
    except Exception as e:
        raise PushError(f"ntfy 연결 실패: {e}")


def _won(n):
    return f"{int(n):,}원"


def item_lines(x, dday):
    parts = [x.get("org") or x.get("demand") or ""]
    def fmt(label, v):
        return f"{label} {v[5:16].replace('-', '/')} ({dday(v)})" if v else ""
    if x.get("compe"):
        main = fmt("참가등록마감", x.get("rgstClose", ""))
        parts.append(main or "⚠ 참가등록 마감일 원문 확인")
    else:
        main = fmt("입찰마감", x.get("close", ""))
        parts.append(main or "⚠ 입찰 마감일 원문 확인")
        if x.get("qualClose"):
            parts.append(fmt("자격등록마감", x["qualClose"]))
    amt = x.get("price") or x.get("budget")
    if amt:
        parts.append(f"추정 {amt / 1e8:.2f}억" if amt >= 1e8 else f"추정 {amt // 10000:,}만")
    line = " · ".join(p for p in parts if p)
    b = x.get("bid") or {}
    if b.get("amount"):
        line += f"\n추천 투찰 {_won(b['amount'])}"
    for dl in (x.get("docLines") or [])[:2]:
        line += f"\n공고문: {dl[:70]}"
    if x.get("flags"):
        line += f"\n⚠ {', '.join(x['flags'])}"
    return line


def send_all(topic, new_items, open_items, app_url, dday, app_name="입찰전문요원"):
    icon = app_url.rstrip("/") + "/icon-192.png"
    soon = [x for x in open_items if dday(x.get("_deadline", "")) in ("D-day", "D-1")]

    # 1) 새 공고마다 한 건씩 — 누르면 나라장터 원문, 버튼으로 앱
    for x in new_items[:MAX_EACH]:
        region = "전국" if x.get("region") == "전국" else f"{x.get('region')} 제한"
        cats = "/".join(x.get("cats") or [])
        acts = [{"action": "view", "label": "앱에서 보기", "url": app_url}]
        if x.get("url"):
            acts.insert(0, {"action": "view", "label": "공고 원문", "url": x["url"]})
        publish(topic, f"[{cats}·{region}] {x['title']}", item_lines(x, dday),
                click=x.get("url") or app_url, tags=["new"], priority=4, actions=acts, icon=icon)

    # 2) 요약 한 건
    if new_items:
        more = f"\n(개별 알림은 {MAX_EACH}건까지, 나머지는 앱에서)" if len(new_items) > MAX_EACH else ""
        msg = f"새 공고 {len(new_items)}건 · 진행 중 {len(open_items)}건" + (f" · 마감 임박 {len(soon)}건" if soon else "") + more
        publish(topic, f"{app_name} 오늘의 공고", msg, click=app_url, tags=["clipboard"], priority=3, icon=icon)
    else:
        msg = f"새 공고 없음 · 진행 중 {len(open_items)}건"
        publish(topic, f"{app_name} 오늘의 공고", msg, click=app_url, tags=["clipboard"], priority=2, icon=icon)

    # 3) 오늘·내일 마감 알림 (높은 우선순위)
    if soon:
        lines = []
        for x in soon[:6]:
            b = (x.get("bid") or {}).get("amount")
            lines.append(f"• {x.get('_deadlineLabel', '')} {dday(x['_deadline'])} {x['_deadline'][11:16]} {x['title'][:24]}" + (f" — {_won(b)}" if b else ""))
        publish(topic, f"⏰ 마감 임박 {len(soon)}건", "\n".join(lines), click=app_url,
                tags=["alarm_clock"], priority=5, icon=icon)
