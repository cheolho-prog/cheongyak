# 청약 알리미

서울·경기 지역의 LH·SH·민간임대 **임대주택** 공고(분양 제외)를 하루 두 번 모아 아이폰 앱(PWA) 달력에 보여 주고, 내 조건으로 신청 가능 여부를 판정해 푸시 알림을 보냅니다.

- 앱 주소: https://cheolho-prog.github.io/cheongyak/
- 판정: 🔵 신청 가능 / 🟡 확인 필요 / 대상 아님(기본 숨김)

## 구조

```
GitHub Actions (매일 08:00, 18:00 KST)
  └ collector/collect.py
      ├ sources.py   LH 임대공고 · 청약홈 민간임대 · 마이홈 공공주택 모집공고 API 수집
      │              (서울·경기 임대만, 마이홈과 겹치는 LH 공고는 합치고 정정공고는 최신본만)
      │              LH 공고는 공급정보 API로 단지·주택형(대상 계층)·전용면적·모집 세대수,
      │              마이홈은 단지별 대표 보증금·월세를 붙임 (카드의 '공급 정보' 토글)
      ├ sh.py        SH는 API가 없어 인터넷청약 '주택임대' 게시판에서 모집 공고와 일정을 읽음
      │              (홈페이지 구조가 바뀌면 실패 → 앱 상단에 경고 표시)
      ├ net.py       일시 장애 재시도, 오류 문구에서 주소·인증키 제거 (결과 파일과 로그가 공개되므로)
      │              실패한 출처는 지난번 공고를 유지
      ├ pdf_rent.py  영구임대는 API 금액이 수급자 기준이라, 공고문 PDF 표에서 '수급자 외' 금액을 읽음
      │              (표 읽는 방식을 바꾸면 PARSER_VERSION을 올려야 다시 읽음)
      ├ rules.py     내 조건(PROFILE_JSON)으로 자격 판정
      ├ push.py      새 공고 / 오늘 접수 시작 / 내일 마감 → 아이폰 푸시
      └ → docs/data/notices.json 저장
GitHub Pages (docs/)
  ├ index.html, app.js, style.css   앱 화면 (달력 · 목록 · 지원 · 내 조건 · 알림)
  │                                  '지원' 기록(결과·메모)은 휴대폰 localStorage에만 저장
  ├ rules.json                       판정 규칙 (앱과 수집기가 함께 사용)
  └ sw.js, manifest.webmanifest      홈 화면 설치·푸시 수신
```

## 자격 판정

`docs/rules.json` 한 파일에 있는 규칙으로 앱(`app.js`의 `judge`)과 수집기(`rules.py`의 `judge_detail`)가 같은 결과를 냅니다. 한쪽을 고치면 다른 쪽도 같이 고쳐야 합니다.

| 확인 항목 | 방법 |
|---|---|
| 대상 계층 | 공고 제목의 고령자·신혼·신생아·청년·다자녀·수급자 단어 → 나이·혼인·자녀 등과 비교 |
| 무주택 | 공공임대·공공지원민간임대는 무주택 세대 필요 |
| 소득 | 공고 유형별 도시근로자 월평균소득 비율(50~150%), 청년 공고는 부모 소득 합산도 확인 |
| 자산·자동차 | 유형별 추정 한도. 넘으면 '확인 필요'로만 표시 (공고마다 달라서) |
| 거주지 | 장기전세 등은 서울 거주 |

금액 기준은 매년 바뀌는 추정치입니다. 공고문과 다르면 `docs/rules.json`을 고치세요. 판정은 참고용이고 신청 전에는 공고문을 꼭 확인해야 합니다.

## GitHub Secrets

| 이름 | 내용 |
|---|---|
| `DATA_GO_KR_KEY` | 공공데이터포털 인증키 |
| `VAPID_PRIVATE_KEY` | 푸시 서명 키 (`.secrets/vapid_private_key.txt`, Git에 올라가지 않음) |
| `PUSH_SUBSCRIPTIONS` | 앱 '알림' 탭에서 복사한 값 (앱을 다시 설치하면 다시 등록) |
| `PROFILE_JSON` | 앱 '알림' 탭에서 복사한 내 조건 (내 조건을 바꾸면 다시 등록) |

앱 기능을 수정해도 Secrets를 다시 등록할 필요는 없습니다.

## 자주 쓰는 작업

- 수동 실행·테스트 알림: 저장소 **Actions → 청약 공고 수집 → Run workflow** (테스트 알림 보내기 체크)
- 내 PC에서 API 점검:
  ```powershell
  pip install -r requirements.txt
  ```
  ```powershell
  $env:DATA_GO_KR_KEY = "인증키"; python collector/collect.py --probe
  ```
- 수집만 (알림 없이): `python collector/collect.py --no-push`
- 아이콘 다시 만들기: `python tools/make_icons.py`
- 푸시 키는 `tools/gen_vapid.py`로 만들었습니다. 다시 만들면(`--force`) 기존 알림 구독이 모두 무효가 됩니다.
