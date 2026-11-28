"""Web Push 발송 (아이폰 홈 화면에 추가한 PWA로 전달)."""
from __future__ import annotations

import json
import os

from pywebpush import WebPushException, webpush


def load_subscriptions() -> list[dict]:
    raw = os.environ.get("PUSH_SUBSCRIPTIONS", "").strip()
    if not raw:
        return []
    data = json.loads(raw)
    return data if isinstance(data, list) else [data]


def send_all(title: str, body: str, url: str, tag: str) -> int:
    private_key = os.environ.get("VAPID_PRIVATE_KEY", "").strip()
    subject = os.environ.get("VAPID_SUBJECT", "").strip() or "mailto:admin@localhost.invalid"
    subs = load_subscriptions()
    if not private_key or not subs:
        print("  (푸시 생략: VAPID_PRIVATE_KEY 또는 PUSH_SUBSCRIPTIONS 없음)")
        return 0
    payload = json.dumps({"title": title, "body": body, "url": url, "tag": tag}, ensure_ascii=False)
    sent = 0
    for sub in subs:
        try:
            webpush(
                subscription_info=sub,
                data=payload,
                vapid_private_key=private_key,
                vapid_claims={"sub": subject},
                ttl=86400,
            )
            sent += 1
        except WebPushException as exc:
            status = getattr(exc.response, "status_code", None)
            print(f"  푸시 실패 (HTTP {status}): {exc}")
            if status in (404, 410):
                print("  → 구독이 만료됐습니다. 앱에서 알림을 다시 켜고 PUSH_SUBSCRIPTIONS를 갱신하세요.")
    return sent
