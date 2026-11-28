# 청약 알리미

서울·경기 지역의 LH, SH, 청약홈 공고를 하루 두 번 모아서 보여 주는 아이폰 웹앱(PWA)입니다. 내 소득 기준에 맞는 공고나 소득과 무관한 공고가 새로 올라오면 푸시 알림을 보냅니다.

## 구조

```
GitHub Actions (매일 08:00, 18:00)
  └ collector/collect.py
      ├ LH 분양임대공고 API        ─┐
      ├ 청약홈 분양정보 API         ├→ docs/data/notices.json (서울·경기, 접수 중·예정)
      ├ 마이홈 공공주택 모집공고 API ─┘     (SH·GH 공고는 주로 여기서 들어옴)
      └ 새 공고 / 오늘 접수 시작 / 내일 마감 → 아이폰으로 푸시
GitHub Pages
  └ docs/ = 앱 (공고 목록, 일정, 내 조건, 알림 설정)
```

- 소득·가구원 수는 **휴대폰에만 저장**됩니다. 알림을 내 소득 기준에 맞춰 거르려면 같은 정보를 GitHub Secret `PROFILE_JSON`에 넣으면 됩니다(선택). Secret은 비공개입니다.
- 소득 기준표와 유형별 비율은 `docs/rules.json`에 있습니다. 매년 바뀌니 공고문과 다르면 이 파일을 고치세요.
- 자격 판정은 **참고용**입니다. 자산 기준, 무주택 여부, 청약통장 같은 세부 조건은 공고문에서 반드시 확인하세요.

## 설정 순서 (처음 한 번)

### 1. 공공데이터포털 인증키 받기
1. https://www.data.go.kr 에 회원가입하고 로그인합니다.
2. 아래 3개 API를 검색해 각각 **활용신청**합니다. 인증키는 하나로 공통이고, 승인은 보통 즉시에서 1~2시간 걸립니다.
   - 한국토지주택공사_분양임대공고문 조회 서비스
   - 한국부동산원_청약홈 분양정보 조회 서비스
   - 국토교통부_마이홈포털 공공주택 모집공고 조회 서비스
3. 마이페이지에서 **일반 인증키(Decoding)**를 복사해 둡니다.

### 2. 키가 잘 동작하는지 내 PC에서 확인 (권장)
```powershell
pip install -r requirements.txt
```
```powershell
$env:DATA_GO_KR_KEY = "여기에_인증키"; python collector/collect.py --probe
```
각 API의 응답 예시와 서울·경기 공고 수가 출력됩니다. 실패하는 출처가 있으면 출력 내용을 Claude에게 보여 주면 고칠 수 있습니다. 특히 마이홈 API는 주소와 필드명을 공식 문서로 확인하지 못해서 수정이 필요할 수 있습니다.

### 3. GitHub 저장소 만들기
1. https://github.com 에서 새 저장소를 만듭니다(예: `cheongyak`). 무료 계정으로 Pages를 쓰려면 **Public**이어야 합니다. 개인정보는 저장소에 들어가지 않습니다.
2. 이 폴더를 올립니다.
   ```powershell
   git init; git add .; git commit -m "청약 알리미"
   ```
   ```powershell
   git branch -M main; git remote add origin https://github.com/내아이디/cheongyak.git; git push -u origin main
   ```
3. 저장소 **Settings → Pages**에서 Source를 `Deploy from a branch`, Branch를 `main`과 `/docs`로 지정합니다.
   → 앱 주소: `https://내아이디.github.io/cheongyak/`

### 4. Secrets 등록
저장소 **Settings → Secrets and variables → Actions → New repository secret**에서 등록합니다.

| 이름 | 값 |
|---|---|
| `DATA_GO_KR_KEY` | 공공데이터포털 인증키 |
| `VAPID_PRIVATE_KEY` | `.secrets/vapid_private_key.txt` 파일 내용 (이 파일은 Git에 올라가지 않음) |
| `PUSH_SUBSCRIPTIONS` | 5단계에서 앱이 보여 주는 값 |
| `PROFILE_JSON` | (선택) 5단계에서 앱이 보여 주는 값 |

### 5. 아이폰에 설치하고 알림 켜기 (iOS 16.4 이상)
1. 아이폰 **Safari**로 앱 주소를 엽니다.
2. 공유 버튼 → **홈 화면에 추가**를 누릅니다.
3. 홈 화면의 **청약 알리미**를 열고 **내 조건** 탭에서 가구원 수와 월소득을 입력합니다.
4. **알림** 탭에서 **알림 켜기**를 누르고 허용합니다.
5. 화면에 나온 `PUSH_SUBSCRIPTIONS`와 `PROFILE_JSON` 값을 복사해 4단계 Secrets에 등록합니다.

### 6. 첫 실행
저장소 **Actions → 청약 공고 수집 → Run workflow**를 누릅니다. 이후에는 매일 08:00과 18:00에 자동으로 실행됩니다.
첫 실행은 기존 공고를 모두 저장만 하고 알림은 보내지 않습니다. 다음 실행부터 새 공고를 알려 줍니다.

## 참고
- 아이폰에서 앱을 지웠다가 다시 설치하면 구독 정보가 바뀝니다. 그때는 `PUSH_SUBSCRIPTIONS`를 다시 등록하세요.
- `tools/gen_vapid.py --force`로 키를 새로 만들면 기존 구독이 모두 무효가 됩니다.
- 앱 아이콘은 `python tools/make_icons.py`로 다시 만들 수 있습니다.
- GitHub 예약 실행은 몇 분 늦게 시작될 수 있습니다.
