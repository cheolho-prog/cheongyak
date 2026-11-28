"""푸시 서명용 VAPID 키 생성.

- 공개 키 → docs/config.js (앱에 포함, 공개돼도 됨)
- 개인 키 → .secrets/vapid_private_key.txt (Git에 올라가지 않음 → GitHub Secret VAPID_PRIVATE_KEY에 붙여 넣기)

이미 키가 있으면 덮어쓰지 않습니다 (덮어쓰면 기존 알림 구독이 모두 무효가 됨). 새로 만들려면 --force.
"""
import base64
import sys
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

ROOT = Path(__file__).resolve().parent.parent
PRIV_PATH = ROOT / ".secrets" / "vapid_private_key.txt"
CONFIG_PATH = ROOT / "docs" / "config.js"


def b64url(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def main() -> None:
    if PRIV_PATH.exists() and "--force" not in sys.argv:
        print(f"이미 키가 있습니다: {PRIV_PATH}\n새로 만들려면 --force (기존 구독은 다시 등록해야 함)")
        return
    key = ec.generate_private_key(ec.SECP256R1())
    priv = key.private_numbers().private_value.to_bytes(32, "big")
    pub = key.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    PRIV_PATH.parent.mkdir(exist_ok=True)
    PRIV_PATH.write_text(b64url(priv), encoding="utf-8")
    CONFIG_PATH.write_text(
        "// 푸시 공개 키 (tools/gen_vapid.py가 생성). 공개돼도 안전합니다.\n"
        f'window.APP_CONFIG = {{ vapidPublicKey: "{b64url(pub)}" }};\n',
        encoding="utf-8",
    )
    print(f"공개 키 → {CONFIG_PATH}")
    print(f"개인 키 → {PRIV_PATH}  (이 파일 내용을 GitHub Secret VAPID_PRIVATE_KEY에 등록하세요)")


if __name__ == "__main__":
    main()
