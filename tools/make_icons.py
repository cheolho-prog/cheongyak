"""앱 아이콘 PNG 생성 (외부 라이브러리 없이): 청록 배경에 흰 집 모양."""
import struct
import zlib
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "docs" / "icons"
BG = (15, 118, 110)
FG = (255, 255, 255)
ACCENT = (250, 204, 21)


def pixel(x: float, y: float):
    # 좌표는 0~1. 지붕(삼각형) + 몸체(사각형) + 문 + 알림 점
    if (x - 0.74) ** 2 + (y - 0.27) ** 2 < 0.075 ** 2:
        return ACCENT
    roof = 0.22 <= y <= 0.47 and abs(x - 0.5) <= (y - 0.22) * 1.32
    body = 0.45 <= y <= 0.76 and 0.29 <= x <= 0.71
    door = 0.58 <= y <= 0.76 and 0.45 <= x <= 0.55
    if door:
        return BG
    if roof or body:
        return FG
    return BG


def png(size: int) -> bytes:
    rows = bytearray()
    for j in range(size):
        rows.append(0)
        for i in range(size):
            rows.extend(pixel((i + 0.5) / size, (j + 0.5) / size))
    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
    ihdr = struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(bytes(rows), 9)) + chunk(b"IEND", b"")


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    for s in (180, 192, 512):
        (OUT / f"icon-{s}.png").write_bytes(png(s))
        print("icon", s)
