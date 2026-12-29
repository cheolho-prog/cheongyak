"""네트워크 공통 처리: 일시 장애 재시도, 인증키가 섞이지 않는 오류 문구.

requests의 오류 메시지에는 요청 주소가 통째로 들어 있고, 공공데이터포털 주소에는 인증키가 들어 있다.
수집 결과(notices.json)와 실행 로그는 공개되므로 예외 문구를 그대로 저장하거나 출력하지 말고 safe_error()를 쓴다.
"""
from __future__ import annotations

import os
import re
import time
import urllib.parse

import requests

HEADERS = {"User-Agent": "cheongyak-alert/1.0"}
TIMEOUT = (10, 30)  # 연결, 응답(초)
WAITS = (5, 15, 40)  # 재시도 전에 쉬는 시간(초)


class PartialFailure(RuntimeError):
    """일부만 받은 경우. 받은 공고는 items에 담아 버리지 않는다."""

    def __init__(self, message: str, items: list[dict]):
        super().__init__(message)
        self.items = items


def scrub(text: str) -> str:
    """문자열에서 인증키를 지운다."""
    text = re.sub(r"(serviceKey=)[^&\s'\")]+", r"\1***", str(text), flags=re.I)
    key = os.environ.get("DATA_GO_KR_KEY", "").strip()
    if key:
        for form in {key, urllib.parse.unquote(key), urllib.parse.quote(key, safe=""),
                     urllib.parse.quote(urllib.parse.unquote(key), safe="")}:
            text = text.replace(form, "***")
    return text


def safe_error(exc: Exception) -> str:
    """사람이 읽을 짧은 오류 문구. 주소나 키는 넣지 않는다."""
    if isinstance(exc, requests.Timeout):
        return "응답 시간 초과"
    if isinstance(exc, requests.HTTPError) and exc.response is not None:
        return f"서버 오류 (HTTP {exc.response.status_code})"
    if isinstance(exc, requests.RequestException):
        return "서버 연결 끊김"
    return re.sub(r"https?://\S+", "", scrub(exc))[:150]


def get(url: str, params: dict | None = None, retries: int = 3, check=None) -> requests.Response:
    """GET. 끊김·시간 초과·5xx·429와 check 실패(형식이 다른 응답)는 쉬었다가 다시 시도한다."""
    for attempt in range(retries + 1):
        try:
            resp = requests.get(url, params=params, headers=HEADERS, timeout=TIMEOUT)
            resp.raise_for_status()
            if check:
                check(resp)
            return resp
        except (requests.RequestException, ValueError) as exc:
            code = getattr(getattr(exc, "response", None), "status_code", None)
            permanent = code is not None and code < 500 and code != 429
            if permanent or attempt == retries:
                raise
            time.sleep(WAITS[min(attempt, len(WAITS) - 1)])
    raise AssertionError("unreachable")
