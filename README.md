# 사업자 안심체크 — 사업자 상태조회 · 2026 정부지원금 매칭

거래 전 사업자 상태를 국세청 공공데이터로 확인하고, 우리 가게 조건(업종·지역·창업연차·매출)에 맞는
2026년 소상공인·창업 지원사업을 골라 공식 신청처로 연결하는 정적 웹서비스입니다.

- **실데이터만 표시합니다.** 국세청 상태조회는 실제 API 호출 결과만 보여 주고, 샘플·데모 사업자 결과를 만들어 내는 분기는 코드에 없습니다.
- 서비스키가 없거나 프록시에 연결되지 않으면 **“실시간 연동 대기” 안내**만 표시하고, 홈택스 직접 확인 링크를 제공합니다.
- 프런트엔드는 Cloudflare Pages 정적 호스팅, 백엔드는 Pages Functions 1개(`/api/biz-status`)뿐입니다.

## 파일 구성

| 파일 | 역할 |
| --- | --- |
| `index.html` | 본문 + SEO 메타 + JSON-LD(WebApplication·FAQPage) + 애드센스 3곳 + FAQ 5개 |
| `style.css` | 전체 디자인(반응형, 인쇄 스타일, 광고 미충전 시 축소) |
| `app.js` | 체크섬 검사·조회 UI·결과 카드·거래 체크리스트·지원금 매칭 엔진 |
| `data/programs.json` | 2026년 지원사업 14건(자격 규칙·금리·한도·접수 일정·공식 링크·출처) |
| `functions/api/biz-status.js` | Cloudflare Pages Function — 국세청 상태조회 프록시(`DATA_GO_KR_API_KEY`) |
| `privacy.html` | 개인정보처리방침(조회값 미저장, 광고 쿠키 안내) |
| `ads.txt` | `google.com, pub-3132562341790872, DIRECT, f08c47fec0942fa0` |
| `robots.txt`, `sitemap.xml`, `_headers` | 수집·보안 헤더 |
| `tools/dev_server.py` | 로컬 미리보기 서버(정적 + 같은 계약의 프록시, 키 없으면 503 NO_KEY) |
| `tools/verify_live.py` | 실연동 검증(서비스키로 실제 국세청 호출 + 화면 확인 + 스크린샷) |
| `tests/test_ui.py` | Playwright 검증 95건 + PC·모바일 스크린샷 |
| `tests/fixtures/nts-status-real.json` | 2026-12-15 실제 응답 저장본(모듈 파싱 회귀 테스트용) |
| `screenshots/` | 결과 스크린샷 |

## 국세청 API 연동

- 엔드포인트: `POST https://api.odcloud.kr/api/nts-businessman/v1/status?serviceKey=…`, 본문 `{"b_no":["1234567890"]}`
- 데이터: 공공데이터포털 **국세청_사업자등록정보 진위확인 및 상태조회 서비스**(15081808) 중 **상태조회**
- 응답 필드: `b_stt_cd`(01 계속·02 휴업·03 폐업), `tax_type_cd`(01 일반·02 간이·03 과세특례·04 면세·07 간이(세금계산서)), `end_dt`(폐업일)

### 배포 시 (Cloudflare Pages)

1. Pages 프로젝트의 **Settings → Environment variables** 에 `DATA_GO_KR_API_KEY` 추가(Production·Preview 모두).
2. `functions/` 폴더는 Pages가 자동으로 `/api/biz-status` 라우트로 인식합니다. 별도 빌드 명령은 필요 없습니다(빌드 출력 디렉터리 = 이 폴더).
3. `https://biz.1yeol.com` 연결은 `biz` CNAME → `<project>.pages.dev` (프록시 켜기).
4. 배포 후 `https://<도메인>/api/biz-status` 를 POST로 호출해 실제 결과가 오는지 확인합니다.

### 로컬에서

```bash
export DATA_GO_KR_API_KEY='공공데이터포털 서비스키'
python3 tools/dev_server.py 8080     # http://127.0.0.1:8080
```

키 없이 띄워도 화면은 정상이고, 조회하면 “실시간 연동 대기” 상태가 표시됩니다(가짜 결과 없음).

## 테스트

```bash
# 기능·UI 95건 + 스크린샷
LD_LIBRARY_PATH=/workspace/.libs/usr/lib/x86_64-linux-gnu python3 tests/test_ui.py

# 실연동 검증(키 필요)
LD_LIBRARY_PATH=/workspace/.libs/usr/lib/x86_64-linux-gnu python3 tools/verify_live.py
```

`test_ui.py`가 확인하는 것

1. 체크섬: 공개 예시 `1248100998` 정상, 끝자리 변조·9자리·문자 거부, 입력 자동 하이픈
2. 조회 상태 3종: 키 미설정(대기) / 실응답 렌더링 / 업스트림 오류 + 재시도
3. `functions/api/biz-status.js` 모듈 직접 검증: 200·400·503 NO_KEY·502 AUTH·504 TIMEOUT, 엔드포인트·본문 형태, 실제 응답 파싱
4. 매칭 규칙: 상황(정상/매출감소/폐업준비), 예비창업, 비수도권 우대금리, 소상공인 매출 기준 초과, 만 39세 초과, 창업연차 초과
5. 레이아웃: 가로 스크롤 없음, 모바일 1열 폼, 광고 미충전 시 축소, 콘솔 오류 없음
6. 프록시 없는 정적 미리보기에서도 대기 안내 + 가짜 결과 없음

## 데이터 출처 (2026-12-15 확인)

- 중소벤처기업부 공고 제2026-616호 「2026년 소상공인 정책자금 융자사업」 변경 공고(2026.11.24)
- 소상공인시장진흥공단 정책자금 누리집 금리안내(2026년 4분기, 10.6 적용) — 기준금리 4.12%
- 기업마당·소상공인24 공고: 희망리턴패키지(경영개선·재창업·원스톱폐업), 스마트상점 1·2차, 온라인판로
- 창업진흥원 사업안내: 예비창업패키지(예산 491.25억, 300명), 초기창업패키지(최대 1억·딥테크 1.5억)
- 중소벤처기업진흥공단: 청년창업사관학교 16기(950명, 기본 최대 1억·심화 최대 2억)
- 고용노동부·보건복지부 2026년 사회보험사각지대해소 사업 운영지침(두루누리)
- 중소기업중앙회 노란우산 안내(2026.10.01)
- 소상공인기본법 시행령 제3조(상시근로자 5명/10명), 중소기업기본법 시행령 별표 3(업종별 소기업 매출 기준)

## 운영 메모

- 금리·한도·접수 일정은 분기/연도마다 바뀝니다. `data/programs.json`의 `terms`·`schedule`·`source`만 갱신하면 화면에 바로 반영됩니다.
- 2026년 접수가 끝난 사업은 카드에 `2026년 마감` + 다음 공고 시기를 표시합니다.
- 애드센스: `ca-pub-3132562341790872` / 슬롯 `8819669929` 3곳. 광고가 채워지지 않으면(`data-ad-status="unfilled"`) 영역을 얇은 점선 띠로 축소해 빈 박스가 남지 않습니다.

---

배포: Cloudflare Pages · Git 자동배포(`main` 푸시 시 자동 반영, 빌드 명령 없음) · 2026-12-15 연결
