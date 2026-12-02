# PhotoCurator

개인 Google Photos 라이브러리를 정리하는 도구입니다. 유사 사진 중 best 1장만 남기고, 의미 없는 사진을 지우고, 앨범 구조를 새로 만듭니다.

Google Photos는 공식 API로 전체 라이브러리를 읽거나 사진을 지울 수 없습니다(2025년 3월 이후). 그래서 **분석은 Takeout으로 받은 사본으로 로컬에서 하고, 삭제는 로그인한 브라우저를 조종해서** 합니다.

## 진행 상황 (2026-11-28 기준)

회사 PC에서 2018년 샘플(469개)로 도구를 만들고 검증했습니다. **실제 라이브러리 전체(약 12.7GB)에는 아직 아무것도 적용하지 않았고, Google Photos에서 지운 사진도 없습니다.**

| 기능 | 명령 | 상태 |
|---|---|---|
| Takeout 인덱싱, 완전 중복 탐지 | `extract` `index` `stats` `dupes` | 실제 샘플로 검증 (469개 전부 메타데이터 매칭) |
| 유사 사진 묶음 + best 1장 추천 | `analyze` `group` | 실제 샘플로 검증. 묶음은 잘 맞음, best 선택은 대체로 괜찮음 |
| 의미 없는 사진 분류 | `junk` | **검증 부족.** 샘플에 스크린샷이 없었음 |
| 검토 페이지 (유지/삭제 결정) | `group`·`junk`가 생성 | 생성까지 확인. 브라우저에서 눌러 보는 것은 미확인 |
| Google Photos 휴지통 이동 | `delete` | 실제 Google Photos에서 9장으로 검증 (2026-11-29) |
| PC 폴더 사진 정리 후 업로드용 폴더 만들기 | `--lib` `overlap` `export` | 샘플을 둘로 나눠 검증 |
| 앨범 구조 제안 + 작업 페이지 | `albums` | 실제 샘플로 생성까지 확인 |

## 집 노트북에서 시작하기

64비트 Python 3.10 이상이 필요합니다.

```powershell
git clone https://github.com/pneuma17/PhotoCurator.git
cd PhotoCurator
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e .[ml,delete]
```

`python -c "import struct; print(struct.calcsize('P')*8)"`가 `64`를 출력해야 합니다. 32비트면 분석 라이브러리가 설치되지 않습니다.

이후 명령은 모두 아래 형태입니다. 줄여 쓰려면 `$pc = ".\.venv\Scripts\python.exe"` 로 두고 `& $pc -I -m photocurator ...` 로 실행합니다.

```powershell
.\.venv\Scripts\python.exe -I -m photocurator <명령>
```

## 남은 작업 순서

### 1. Takeout 전체 받기

[takeout.google.com](https://takeout.google.com)에서 **Google 포토만** 선택하고, 파일 형식 `.zip`, 크기 `50GB`로 내보냅니다. 받은 zip을 `takeout\` 폴더에 넣습니다.

### 2. 분석

```powershell
& $pc -I -m photocurator extract
& $pc -I -m photocurator index
& $pc -I -m photocurator stats
& $pc -I -m photocurator analyze
& $pc -I -m photocurator group
& $pc -I -m photocurator junk
```

- `stats`에서 "Takeout 메타데이터 없음"이 많으면 파일명 매칭 규칙을 손봐야 합니다(`photocurator/takeout.py`).
- `analyze`는 처음 실행할 때 모델(약 600MB)을 내려받습니다. CPU만으로 사진 400장에 40초 정도였습니다.

### 3. 검토

`data\google\review.html`을 열어 사진을 눌러 유지/삭제를 정하고, "삭제 목록 내보내기"로 받은 `decisions.json`을 `data\google\`에 넣습니다.

기간이 길면 나눠서 합니다. 위쪽에서 연도(필요하면 달)를 골라 그 기간만 보고, 다 본 연도는 "이 연도 검토 완료"에 체크합니다. 선택과 완료 표시는 브라우저에 저장되므로 며칠에 걸쳐 이어서 할 수 있습니다. 내보내기는 검토 완료한 연도의 삭제 목록만 담으므로, 일부 연도만 끝낸 상태에서 내보내 4번 삭제를 먼저 돌려도 됩니다(`delete`는 이미 처리한 사진을 건너뜁니다).

전체 라이브러리에서 먼저 확인할 것:

- **의미 없는 사진 분류가 쓸 만한지.** 스크린샷·문서가 제대로 잡히는지, 가족 사진이 잘못 들어오는지 봅니다. 기준은 `junk --min-prob`, `--dark`, `--blurry`로 조정합니다. 이 섹션의 기본값은 "유지"입니다.
- **묶음 기준.** 기본 유사도 0.90은 "같은 구도의 사실상 같은 사진"만 묶습니다. `group --threshold 0.85`로 낮추면 더 많이 묶이지만 포즈가 다른 사진이 섞입니다.

### 4. 삭제 (처음 실행은 반드시 연습 모드)

```powershell
& $pc -I -m photocurator delete --dry-run --limit 5   # 열어 보기만 함
& $pc -I -m photocurator delete --limit 5             # 5장만 실제로 휴지통으로
& $pc -I -m photocurator delete                       # 휴지통 확인 후 전체
```

- 전용 브라우저 창이 열리면 개인 Google 계정으로 직접 로그인합니다.
- 휴지통으로만 보내므로 30일 안에 복구할 수 있습니다(2026년 11월 Google 안내 기준, 이전에는 60일).
- 열린 사진의 파일명이 목록과 다르면 건너뛰고, 연속 3번 실패하면 멈춥니다. 결과는 `data\google\delete_log.jsonl`에 남고, 다시 실행하면 남은 것만 처리합니다.
- 2026-11-29에 실제 Google Photos에서 9장으로 검증했습니다. 삭제 후 사진을 다시 열어 휴지통 상태("N일 후 완전히 삭제됩니다")인지 확인하고, 아니면 `failed:not-in-trash`로 기록합니다. 화면이 바뀌어 `skipped`·`failed`가 나오면 `photocurator/delete.py`의 `process_one`을 고쳐야 합니다.

### 5. PC에 내려받아 둔 사진 정리 후 다시 올리기

```powershell
& $pc -I -m photocurator --lib local --root "D:\사진폴더" index
& $pc -I -m photocurator --lib local analyze
& $pc -I -m photocurator --lib local overlap
& $pc -I -m photocurator --lib local group
& $pc -I -m photocurator --lib local junk
#   data\local\review.html 검토 → decisions.json 을 data\local\ 에 저장
& $pc -I -m photocurator --lib local export "D:\업로드용"
```

- `overlap`은 Google Photos에 이미 있는 사진(같은 파일, 재압축 사본)을 찾아 검토 페이지 맨 위에 "제외" 추천으로 보여 줍니다. 연사 중 한 장만 Google에 남아 있으면 다른 컷을 같은 사진으로 볼 수 있으니 이 섹션은 훑어봐야 합니다.
- `export`는 복사만 하고 원본은 건드리지 않습니다. 만들어진 폴더를 Google Photos 웹에 끌어다 놓아 올립니다.
- 4번 삭제를 끝낸 뒤 Takeout을 다시 받아 `index`·`analyze`를 돌리고 `overlap`을 하면 더 정확합니다.

### 6. 앨범 만들기

삭제와 재업로드가 끝난 뒤에 합니다.

```powershell
& $pc -I -m photocurator albums
```

`data\google\albums.html`에서 이벤트별 앨범 이름을 정하고, 그해 베스트를 고르고, Google Photos에 직접 옮깁니다(첫 사진 선택 → 마지막 사진 Shift+클릭 → 새 앨범). 기존 사진을 앨범에 넣는 API가 없어서 이 단계는 수동입니다.

확정한 앨범 구조:

| 종류 | 이름 규칙 | 넣는 것 |
|---|---|---|
| 이벤트 | `YYYY-MM 제목` (예: `2018-10 제주 여행`) | 8개 이상 모인 나들이·여행·행사 |
| 연간 베스트 | `YYYY 베스트` | 그해 대표 사진 30~50장 |
| 상시 | `★ 제목` (예: `★ 아이 작품·편지`) | 해를 넘겨 쌓이는 주제, 전체 3~5개 |

- 기존 앨범은 지우고 새 규칙으로 다시 만듭니다. Google Photos에서 앨범을 삭제해도 사진은 지워지지 않습니다.
- 공유 앨범은 만들지 않습니다.
- 날짜·인물·장소는 Google Photos 검색에 맡기고 앨범으로 만들지 않습니다.
- 일상 사진은 앨범 없이 타임라인에 둡니다.

## 아직 만들지 않은 것

- **동영상 정리.** 샘플에서 용량의 76%가 동영상이었지만 분석 대상이 아닙니다. 지금은 모두 유지됩니다.
- **얼굴 기반 best 선정.** 지금은 선명도 60%, 해상도 20%, 노출 20%로만 고릅니다. 눈 감김·표정은 보지 않습니다.
- **상시 앨범 제안.** 전체 라이브러리에서 반복되는 주제를 본 뒤 정하기로 했습니다.
- **앨범 자동 반영.** 수동 체크리스트 방식만 있습니다.

## 구조

- 사진, 분석 결과, 브라우저 프로필은 `takeout\`, `data\`에 있고 저장소에 올리지 않습니다(`.gitignore`).
- 라이브러리(`--lib`)는 사진 보관처 하나이며 `data\<이름>\`에 `photos.db`, `thumbs\`, `review.html`, `albums.html`이 생깁니다. 기본값은 `google`입니다.
- `-I` 옵션은 내려받은 사진 폴더 안의 파일이 Python 모듈로 잘못 불려 오지 않게 합니다.

| 파일 | 역할 |
|---|---|
| `takeout.py` | Takeout 폴더 구조 해석, 사진과 메타데이터 JSON 매칭 |
| `indexer.py` | 해시·크기·촬영 시각·위치·URL 기록 |
| `analyze.py` | CLIP 임베딩, 화질 지표, 썸네일 |
| `grouping.py` | 유사 사진 묶음과 best 선정 |
| `junk.py` | 의미 없는 사진 후보 분류 |
| `overlap.py` | 다른 라이브러리에 이미 있는 사진 탐지 |
| `review.py` | 검토 페이지 |
| `export.py` | 업로드용 폴더 복사 |
| `delete.py` | Google Photos 휴지통 이동 (브라우저 자동화) |
| `events.py`, `albums.py` | 이벤트 분할, 앨범 작업 페이지 |
