#!/usr/bin/env python3
"""사업자 안심체크 — 기능·UI 검증 + 스크린샷

실행:
    LD_LIBRARY_PATH=/workspace/.libs/usr/lib/x86_64-linux-gnu python3 tests/test_ui.py

검증 범위
  1. 사업자등록번호 체크섬(정상/오류)과 입력 자동 정리
  2. 조회 상태 3가지: 키 미설정(연동 대기) / 실데이터 렌더링 / 업스트림 오류
  3. functions/api/biz-status.js 모듈 자체(브라우저에서 직접 import, fetch 스텁)
  4. 지원금 매칭 규칙(업종·지역·창업연차·매출·연령·상황)
  5. 모바일 레이아웃(가로 스크롤·폼 배치)

주의: 테스트 서버가 돌려주는 조회 응답은 화면 렌더링 검증용 고정 픽스처다.
제품 코드(app.js / functions)에는 샘플·데모 분기가 없다.
"""
import functools
import http.server
import json
import pathlib
import socketserver
import sys
import threading

from playwright.sync_api import sync_playwright

ROOT = pathlib.Path(__file__).resolve().parent.parent
SHOTS = ROOT / "screenshots"
fails = []
checks = 0


def check(name, got, want=True):
    global checks
    checks += 1
    ok = got == want
    print(("  PASS " if ok else "  FAIL ") + f"{name}: {got!r}" + ("" if ok else f" (기대 {want!r})"))
    if not ok:
        fails.append(name)


def check_in(name, haystack, needle):
    global checks
    checks += 1
    ok = needle in (haystack or "")
    print(("  PASS " if ok else "  FAIL ") + f"{name}: " + ("포함" if ok else f"'{needle}' 없음"))
    if not ok:
        fails.append(name)


# ---------------------------------------------------------------- mock server
MODE = {"value": "live"}  # live | no_key | upstream

FIXTURE_ACTIVE = {
    "b_no": "1234567891", "b_stt": "계속사업자", "b_stt_cd": "01",
    "tax_type": "부가가치세 일반과세자", "tax_type_cd": "01",
    "end_dt": "", "tax_type_change_dt": "20240315", "invoice_apply_dt": "",
    "rbf_tax_type": "해당없음", "rbf_tax_type_cd": "99",
}
FIXTURE_CLOSED = {
    "b_no": "9876543215", "b_stt": "폐업자", "b_stt_cd": "03",
    "tax_type": "부가가치세 일반과세자", "tax_type_cd": "01",
    "end_dt": "20250430", "tax_type_change_dt": "", "invoice_apply_dt": "",
    "rbf_tax_type": "해당없음", "rbf_tax_type_cd": "99",
}
FIXTURE_SIMPLE = {
    "b_no": "5555555553", "b_stt": "계속사업자", "b_stt_cd": "01",
    "tax_type": "부가가치세 간이과세자", "tax_type_cd": "02",
    "end_dt": "", "tax_type_change_dt": "", "invoice_apply_dt": "",
    "rbf_tax_type": "해당없음", "rbf_tax_type_cd": "99",
}
FIXTURES = {"1234567891": FIXTURE_ACTIVE, "9876543215": FIXTURE_CLOSED, "5555555553": FIXTURE_SIMPLE}
FIXTURE_UNKNOWN = {
    "b_no": "3141592650", "b_stt": "", "b_stt_cd": "",
    "tax_type": "국세청에 등록되지 않은 사업자등록번호입니다", "tax_type_cd": "",
    "end_dt": "", "tax_type_change_dt": "", "invoice_apply_dt": "",
}


class Handler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _json(self, status, body):
        raw = json.dumps(body, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(raw)

    def do_POST(self):
        if self.path.split("?")[0] != "/api/biz-status":
            self.send_error(404)
            return
        length = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(length).decode() or "{}")
        if MODE["value"] == "no_key":
            self._json(503, {"ok": False, "code": "NO_KEY", "message": "국세청 실시간 조회 연동 대기 중입니다."})
            return
        if MODE["value"] == "upstream":
            self._json(502, {"ok": False, "code": "UPSTREAM", "message": "국세청 조회가 실패했습니다(HTTP 500)."})
            return
        row = FIXTURES.get(body.get("b_no"), FIXTURE_ACTIVE)
        if body.get("b_no") == "3141592650":
            row = FIXTURE_UNKNOWN
        registered = bool(row["b_stt_cd"])
        self._json(200, {
            "ok": True, "source": "nts", "sourceName": "국세청 사업자등록정보 상태조회",
            "fetchedAt": "2026-12-15T01:20:00.000Z",
            "data": {
                "b_no": row["b_no"], "registered": registered,
                "status": ({"code": row["b_stt_cd"], "label": row["b_stt"]} if registered
                           else {"code": "", "label": "국세청 미등록"}),
                "taxType": {"code": row["tax_type_cd"], "label": row["tax_type"]},
                "closedOn": row["end_dt"] or None,
                "taxTypeChangedOn": row["tax_type_change_dt"] or None,
                "invoiceApplyFrom": None, "previousTaxType": None,
            },
        })


def serve():
    socketserver.ThreadingTCPServer.allow_reuse_address = True
    handler = functools.partial(Handler, directory=str(ROOT))
    httpd = socketserver.ThreadingTCPServer(("127.0.0.1", 0), handler)
    httpd.daemon_threads = True
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd


class StaticOnly(http.server.SimpleHTTPRequestHandler):
    """Pages Functions 없이 정적 파일만 서비스하는 환경(로컬 미리보기)을 재현"""
    def log_message(self, *a):
        pass


def serve_static():
    socketserver.ThreadingTCPServer.allow_reuse_address = True
    handler = functools.partial(StaticOnly, directory=str(ROOT))
    httpd = socketserver.ThreadingTCPServer(("127.0.0.1", 0), handler)
    httpd.daemon_threads = True
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd


# ---------------------------------------------------------------- helpers
def set_selects(pg, **kw):
    for key, val in kw.items():
        sel = {"industry": "#f-industry", "region": "#f-region", "years": "#f-years",
               "revenue": "#f-revenue", "age": "#f-age", "situation": "#f-situation"}[key]
        pg.select_option(sel, val)
    pg.wait_for_timeout(120)


def cards(pg, selector="#match-list .card"):
    return pg.eval_on_selector_all(
        selector,
        "els => els.map(e => ({id: e.dataset.program, level: e.dataset.level, text: e.textContent}))",
    )


def card(pg, pid):
    out = [c for c in cards(pg) if c["id"] == pid]
    return out[0] if out else None


def main():
    SHOTS.mkdir(parents=True, exist_ok=True)
    httpd = serve()
    base = f"http://127.0.0.1:{httpd.server_address[1]}"

    with sync_playwright() as p:
        b = p.chromium.launch(args=["--no-sandbox"])
        ctx = b.new_context(viewport={"width": 1440, "height": 1000}, device_scale_factor=2)
        pg = ctx.new_page()
        errors = []
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.on("console", lambda m: errors.append(m.text) if m.type == "error"
              and "googlesyndication" not in m.text and "adsbygoogle" not in m.text.lower() else None)

        pg.goto(base + "/", wait_until="domcontentloaded")
        pg.wait_for_function("window.__BIZ && window.__BIZ.ready", timeout=8000)
        pg.wait_for_timeout(250)

        print("\n[1] 초기 화면")
        check("광고 영역 수", pg.locator(".ad-slot").count(), 3)
        check("FAQ 항목 수", pg.locator(".faq details").count(), 5)
        check("빈 상태 안내", pg.locator("#result-empty").is_visible(), True)
        check_in("안내 문구", pg.inner_text("#result-empty"), "아직 조회한 번호가 없습니다")
        s = pg.inner_text("#match-summary")
        check_in("요약: 신청 가능성", s, "신청 가능성이 있는 사업 9개")
        check_in("요약: 소상공인 기준", s, "소상공인 기준 충족")

        print("\n[2] 체크섬·입력 정리")
        checksum = pg.evaluate("""() => ({
            validReal: window.__BIZ.isValidBizNo('1248100998'),
            validHyphen: window.__BIZ.isValidBizNo('124-81-00998'),
            badLast: window.__BIZ.isValidBizNo('1248100997'),
            short: window.__BIZ.isValidBizNo('124810099'),
            letters: window.__BIZ.isValidBizNo('abc'),
            ours: window.__BIZ.isValidBizNo('1234567891')
        })""")
        check("체크섬: 공개 예시 1248100998", checksum["validReal"], True)
        check("체크섬: 하이픈 포함", checksum["validHyphen"], True)
        check("체크섬: 끝자리 오류", checksum["badLast"], False)
        check("체크섬: 9자리", checksum["short"], False)
        check("체크섬: 문자", checksum["letters"], False)
        check("체크섬: 테스트 번호", checksum["ours"], True)

        pg.fill("#biz-input", "1248100998")
        check("입력 자동 하이픈", pg.input_value("#biz-input"), "124-81-00998")
        pg.fill("#biz-input", "1248100997")
        pg.click("#lookup-btn")
        pg.wait_for_timeout(150)
        check("체크섬 오류 표시", pg.locator("#biz-error").is_visible(), True)
        check_in("체크섬 오류 문구", pg.inner_text("#biz-error"), "체크섬")
        check("오류 시 요청 안 함(결과 카드 없음)", pg.locator(".result-card").count(), 0)
        pg.screenshot(path=str(SHOTS / "03-pc-checksum-error.png"))

        print("\n[3] 키 미설정 → 실시간 연동 대기(가짜 결과 없음)")
        MODE["value"] = "no_key"
        pg.fill("#biz-input", "1234567891")
        pg.click("#lookup-btn")
        pg.wait_for_selector('[data-state="waiting"]', timeout=5000)
        wait_text = pg.inner_text("#result [data-state='waiting']")
        check_in("대기 안내 제목", wait_text, "국세청 실시간 조회 연동 대기 중입니다")
        check_in("대기 안내: 번호 표시", wait_text, "123-45-67891")
        check_in("대기 안내: 임의 결과 없음", wait_text, "결과를 임의로 만들어 보여 주지 않습니다")
        check("대기 상태에서 결과 카드 없음", pg.locator(".result-card").count(), 0)
        check("대기 상태: 홈택스 대안 링크", pg.locator('#result a[href*="hometax"]').count() >= 1, True)
        pg.screenshot(path=str(SHOTS / "02-pc-lookup-waiting.png"))

        print("\n[4] 실데이터 응답 렌더링 (렌더링 검증용 픽스처)")
        MODE["value"] = "live"
        pg.fill("#biz-input", "1234567891")
        pg.click("#lookup-btn")
        pg.wait_for_selector(".result-card", timeout=5000)
        card_text = pg.inner_text(".result-card")
        check("상태 pill", pg.inner_text(".result-card .pill"), "계속사업자")
        check_in("과세유형", card_text, "부가가치세 일반과세자")
        check_in("최근 과세유형 전환일", card_text, "2024.03.15")
        check_in("체크리스트 제목", card_text, "거래 전 체크리스트")
        check("체크리스트 항목 수", pg.locator(".checklist li").count(), 4)
        check_in("체크리스트: 계좌 예금주", card_text, "예금주")
        check_in("출처 표기", card_text, "출처: 국세청 사업자등록정보 상태조회")
        check("체크박스 동작", pg.locator(".checklist input").first.is_checked(), False)
        pg.locator(".checklist input").first.check()
        check("체크박스 체크", pg.locator(".checklist input").first.is_checked(), True)

        pg.fill("#biz-input", "9876543215")
        pg.click("#lookup-btn")
        pg.wait_for_selector(".result-card", timeout=5000)
        closed_text = pg.inner_text(".result-card")
        check("폐업 pill", pg.inner_text(".result-card .pill"), "폐업자")
        check_in("폐업 안내", closed_text, "폐업일 2025.04.30")
        check_in("폐업 체크리스트", closed_text, "선급금")

        pg.fill("#biz-input", "5555555553")
        pg.click("#lookup-btn")
        pg.wait_for_selector(".result-card", timeout=5000)
        simple_text = pg.inner_text(".result-card")
        check("간이과세 pill", pg.inner_text(".result-card .pill"), "계속사업자")
        check_in("간이과세 체크리스트", simple_text, "간이과세자")

        pg.fill("#biz-input", "3141592650")
        pg.click("#lookup-btn")
        pg.wait_for_selector(".result-card", timeout=5000)
        unknown_text = pg.inner_text(".result-card")
        check("미등록 pill", pg.inner_text(".result-card .pill"), "미등록")
        check_in("미등록 안내", unknown_text, "국세청에 등록되지 않은")
        check_in("미등록 체크리스트", unknown_text, "진위확인")

        print("\n[5] 업스트림 오류 → 재시도 안내")
        MODE["value"] = "upstream"
        pg.fill("#biz-input", "1234567891")
        pg.click("#lookup-btn")
        pg.wait_for_selector('[data-state="error"]', timeout=5000)
        check_in("오류 안내", pg.inner_text("#result"), "조회하지 못했습니다")
        check("오류 시 재시도 버튼", pg.locator('#result [data-retry]').count() >= 1, True)
        MODE["value"] = "live"
        pg.click("#result [data-retry]")
        pg.wait_for_selector(".result-card", timeout=5000)
        check("재시도 후 결과 표시", pg.locator(".result-card").count(), 1)

        print("\n[6] 프록시 모듈(functions/api/biz-status.js) 자체 검증")
        fx = ctx.new_page()
        fx.goto(base + "/tests/fixture.html")
        fn = fx.evaluate("""async () => {
          const mod = await import('/functions/api/biz-status.js');
          const okPayload = {status_code:'OK', data:[{b_no:'1234567891', b_stt:'계속사업자', b_stt_cd:'01',
            tax_type:'부가가치세 일반과세자', tax_type_cd:'01', end_dt:'', tax_type_change_dt:'', invoice_apply_dt:'',
            rbf_tax_type:'해당없음', rbf_tax_type_cd:'99'}]};
          const seen = {};
          const okFetch = async (url, opts) => { seen.url = url; seen.body = opts.body; seen.method = opts.method;
            return new Response(JSON.stringify(okPayload), {status:200, headers:{'Content-Type':'application/json'}}); };
          const r1 = await mod.runStatusLookup({bNo:'123-45-67891', apiKey:'TESTKEY', fetchImpl: okFetch});
          const r2 = await mod.runStatusLookup({bNo:'1234567891', apiKey:'', fetchImpl: okFetch});
          const r3 = await mod.runStatusLookup({bNo:'1234567890', apiKey:'TESTKEY', fetchImpl: okFetch});
          const r4 = await mod.runStatusLookup({bNo:'1234567891', apiKey:'TESTKEY',
            fetchImpl: async () => new Response('denied', {status:401})});
          const r5 = await mod.runStatusLookup({bNo:'1234567891', apiKey:'TESTKEY',
            fetchImpl: async () => { const e = new Error('aborted'); e.name = 'AbortError'; throw e; }});
          const r6 = await mod.runStatusLookup({bNo:'1234567891', apiKey:'TESTKEY',
            fetchImpl: async () => new Response(JSON.stringify({status_code:'ERROR', data:[]}), {status:200})});
          const r7 = await mod.runStatusLookup({bNo:'1234567891', apiKey:'TESTKEY',
            fetchImpl: async () => new Response('not json', {status:200})});
          const r8 = await mod.runStatusLookup({bNo:'1234567891', apiKey:'TESTKEY',
            fetchImpl: async () => new Response(JSON.stringify({status_code:'OK', data:[]}), {status:200})});
          return {r1:r1.status, r1code:r1.body.data.status.code, r1label:r1.body.data.status.label,
                  r1source:r1.body.source, r2:r2.status, r2code:r2.body.code,
                  r3:r3.status, r3code:r3.body.code, r4:r4.status, r4code:r4.body.code,
                  r5:r5.status, r5code:r5.body.code, r6:r6.status, r7:r7.status, r8:r8.status,
                  seenUrl:seen.url, seenBody:seen.body, seenMethod:seen.method};
        }""")
        check("모듈: 정상 200", fn["r1"], 200)
        check("모듈: 상태코드 매핑", fn["r1code"], "01")
        check("모듈: 상태 라벨", fn["r1label"], "계속사업자")
        check("모듈: source=nts", fn["r1source"], "nts")
        check("모듈: 키 없음 503/NO_KEY", (fn["r2"], fn["r2code"]), (503, "NO_KEY"))
        check("모듈: 잘못된 번호 400", (fn["r3"], fn["r3code"]), (400, "BAD_INPUT"))
        check("모듈: 키 거부 502/AUTH", (fn["r4"], fn["r4code"]), (502, "AUTH"))
        check("모듈: 타임아웃 504", (fn["r5"], fn["r5code"]), (504, "TIMEOUT"))
        check("모듈: status_code 오류 502", fn["r6"], 502)
        check("모듈: JSON 아님 502", fn["r7"], 502)
        check("모듈: data 비어 있음 502", fn["r8"], 502)
        check_in("모듈: 국세청 엔드포인트", fn["seenUrl"], "https://api.odcloud.kr/api/nts-businessman/v1/status?serviceKey=TESTKEY")
        check("모듈: POST 방식", fn["seenMethod"], "POST")
        check("모듈: 본문 하이픈 제거", fn["seenBody"], '{"b_no":["1234567891"]}')

        print("\n[6-1] 실제 국세청 응답(2026-12-15 실호출 저장본) 파싱")
        real = json.loads((ROOT / "tests" / "fixtures" / "nts-status-real.json").read_text(encoding="utf-8"))
        fx2 = ctx.new_page()
        fx2.goto(base + "/tests/fixture.html")
        fx2.evaluate("payload => { window.__REAL = payload }", real)
        parsed = fx2.evaluate("""async () => {
          const mod = await import('/functions/api/biz-status.js');
          const r = await mod.runStatusLookup({bNo:'1248100998', apiKey:'K',
            fetchImpl: async () => new Response(JSON.stringify(window.__REAL), {status:200})});
          return {status:r.status, ok:r.body.ok, data:r.body.data};
        }""")
        check("실응답: 200 ok", (parsed["status"], parsed["ok"]), (200, True))
        check("실응답: 등록 사업자", parsed["data"]["registered"], True)
        check("실응답: 상태 라벨", parsed["data"]["status"]["label"], "계속사업자")
        check("실응답: 과세유형 라벨", parsed["data"]["taxType"]["label"], "부가가치세 일반과세자")
        fx2.close()
        fx.close()

        print("\n[7] 지원금 매칭 규칙")
        pg.select_option("#f-industry", "food")
        pg.select_option("#f-region", "seoul")
        pg.select_option("#f-years", "24")
        pg.select_option("#f-revenue", "20000")
        pg.select_option("#f-age", "39")
        pg.select_option("#f-situation", "normal")
        pg.wait_for_timeout(150)
        all_cards = cards(pg)
        check("기본: 표시 카드 9개", len(all_cards), 9)
        check("기본: 일반경영안정자금 = 지금 신청 검토", card(pg, "sbiz-general")["level"], "fit")
        check("기본: 노란우산공제 = 지금 신청 검토", card(pg, "yellow-umbrella")["level"], "fit")
        check("기본: 청년고용연계자금 = 요건 확인", card(pg, "sbiz-youth")["level"], "cond")
        check_in("기본: 카드에 금리 표기", card(pg, "sbiz-general")["text"], "연 4.72%")
        check("기본: 희망리턴 경영개선은 제외 목록", card(pg, "hope-improve"), None)
        check_in("제외 목록 개수 표기", pg.inner_text("#excluded-summary"), "해당되지 않는 사업 5개")
        pg.locator("#excluded-box summary").click()
        pg.wait_for_timeout(150)
        check("제외 목록 펼침", pg.locator("#excluded-list .card").first.is_visible(), True)
        pg.locator("#excluded-box summary").click()

        set_selects(pg, situation="decline")
        check("매출감소: 긴급경영안정자금 등장", card(pg, "sbiz-emergency")["level"], "cond")
        check("매출감소: 희망리턴 경영개선 등장", card(pg, "hope-improve")["level"], "cond")

        set_selects(pg, situation="closing")
        check("폐업준비: 희망리턴 재창업 등장", card(pg, "hope-restart")["level"], "cond")
        check("폐업준비: 원스톱폐업지원 등장", card(pg, "hope-close")["level"], "cond")
        check("폐업준비: 일반경영안정자금 제외", card(pg, "sbiz-general"), None)
        check_in("폐업준비: 제외 사유", [c for c in cards(pg, "#excluded-list .card") if c["id"] == "sbiz-general"][0]["text"], "신청이 제한됩니다")

        set_selects(pg, situation="normal", years="pre")
        pre_cards = cards(pg)
        check("예비창업: 카드 1개", len(pre_cards), 1)
        check("예비창업: 예비창업패키지만", pre_cards[0]["id"] if pre_cards else None, "pre-package")
        check_in("예비창업: 배지", pg.inner_text("#match-summary"), "예비창업")
        check_in("예비창업: 정책자금 제외 사유",
                 [c for c in cards(pg, "#excluded-list .card") if c["id"] == "sbiz-general"][0]["text"], "예비창업")

        set_selects(pg, years="24", region="busan")
        check_in("비수도권: 우대금리 안내", card(pg, "sbiz-general")["text"], "비수도권")

        set_selects(pg, region="seoul", revenue="300000")
        check_in("매출 초과: 배지", pg.inner_text("#match-summary"), "소상공인 기준 초과")
        check("매출 초과: 정책자금 제외", card(pg, "sbiz-general"), None)
        check_in("매출 초과: 사유",
                 [c for c in cards(pg, "#excluded-list .card") if c["id"] == "sbiz-general"][0]["text"], "15억원")

        set_selects(pg, revenue="20000", age="0")
        check("만 40세 이상: 청년창업사관학교 제외", card(pg, "youth-school"), None)
        check_in("만 40세 이상: 사유",
                 [c for c in cards(pg, "#excluded-list .card") if c["id"] == "youth-school"][0]["text"], "만 39세")

        set_selects(pg, age="39", years="60")
        check("3~7년: 청년창업사관학교 제외", card(pg, "youth-school"), None)
        check("3~7년: 초기창업패키지 제외", card(pg, "early-package"), None)
        check("3~7년: 일반경영안정자금 유지", card(pg, "sbiz-general")["level"], "fit")

        print("\n[8] 공식 링크")
        hrefs = pg.eval_on_selector_all("#match-list .card a.btn, #excluded-list .card a.btn",
                                        "els => els.map(e => e.getAttribute('href'))")
        check("공식 링크 존재", len(hrefs) >= 10, True)
        check("정책자금 링크", "https://ols.semas.or.kr" in hrefs, True)
        check("소상공인24 계열 링크", any("sbiz.or.kr" in h for h in hrefs), True)
        check("K-Startup 링크", any("k-startup.go.kr" in h for h in hrefs), True)

        print("\n[9] 스크린샷 (PC)")
        MODE["value"] = "no_key"
        pg.reload(wait_until="domcontentloaded")
        pg.wait_for_function("window.__BIZ && window.__BIZ.ready", timeout=8000)
        pg.add_style_tag(content="html{scroll-behavior:auto !important}")
        set_selects(pg, industry="food", region="seoul", years="24", revenue="20000", age="39", situation="normal")
        pg.evaluate("document.querySelectorAll('.reveal').forEach(e => e.classList.add('in'))")
        pg.wait_for_timeout(3000)
        check("광고 미충전 시 축소(빈 박스 방지)", pg.evaluate("document.querySelectorAll('.ad-slot.is-empty').length"), 3)
        pg.evaluate("window.scrollTo({top:0,behavior:'instant'})")
        pg.wait_for_timeout(400)
        pg.screenshot(path=str(SHOTS / "01-pc-hero.png"))
        # 키 미설정 상태의 조회 결과(연동 대기)
        pg.fill("#biz-input", "1234567891")
        pg.click("#lookup-btn")
        pg.wait_for_selector('[data-state="waiting"]', timeout=5000)
        pg.locator("#lookup").scroll_into_view_if_needed()
        pg.wait_for_timeout(300)
        pg.screenshot(path=str(SHOTS / "02-pc-lookup-waiting.png"))
        pg.locator("#match").scroll_into_view_if_needed()
        pg.wait_for_timeout(300)
        pg.screenshot(path=str(SHOTS / "04-pc-match.png"))
        pg.locator("#faq").scroll_into_view_if_needed()
        pg.wait_for_timeout(300)
        pg.screenshot(path=str(SHOTS / "05-pc-faq.png"))
        pg.screenshot(path=str(SHOTS / "06-pc-full.png"), full_page=True)

        print("\n[10] 모바일 레이아웃 (390×844)")
        m = b.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2,
                          user_agent="Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 "
                                     "(KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1",
                          is_mobile=True, has_touch=True)
        mp = m.new_page()
        merr = []
        mp.on("pageerror", lambda e: merr.append(str(e)))
        mp.goto(base + "/", wait_until="domcontentloaded")
        mp.wait_for_function("window.__BIZ && window.__BIZ.ready", timeout=8000)
        mp.add_style_tag(content="html{scroll-behavior:auto !important}")
        mp.evaluate("document.querySelectorAll('.reveal').forEach(e => e.classList.add('in'))")
        mp.wait_for_timeout(2800)

        check("모바일: 가로 스크롤 없음",
              mp.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1"), True)
        check("모바일: 상단 메뉴 숨김", mp.locator(".site-nav").is_visible(), False)
        box1 = mp.locator("#f-industry").bounding_box()
        box2 = mp.locator("#f-region").bounding_box()
        check("모바일: 폼 1열 배치", box2["y"] > box1["y"] + box1["height"] - 2, True)
        mp.screenshot(path=str(SHOTS / "07-mobile-hero.png"))
        mp.fill("#biz-input", "1234567891")
        mp.click("#lookup-btn")
        mp.wait_for_selector('[data-state="waiting"]', timeout=5000)
        mp.locator("#lookup").scroll_into_view_if_needed()
        mp.wait_for_timeout(200)
        mp.screenshot(path=str(SHOTS / "08-mobile-lookup-waiting.png"))
        mp.locator("#match").scroll_into_view_if_needed()
        mp.wait_for_timeout(250)
        mp.screenshot(path=str(SHOTS / "09-mobile-match.png"))
        check("모바일: 콘솔 오류 없음", merr, [])

        print("\n[11] 콘솔 오류")
        real_errors = [e for e in errors
                       if "googlesyndication" not in e and "net::ERR" not in e
                       and "Failed to load resource" not in e]
        check("PC 콘솔 오류 없음", real_errors, [])

        print("\n[12] 프록시 없는 정적 미리보기(로컬 http.server)에서도 깨지지 않음")
        static_httpd = serve_static()
        sp = ctx.new_page()
        sp.goto(f"http://127.0.0.1:{static_httpd.server_address[1]}/", wait_until="domcontentloaded")
        sp.wait_for_function("window.__BIZ && window.__BIZ.ready", timeout=8000)
        sp.fill("#biz-input", "1234567891")
        sp.click("#lookup-btn")
        sp.wait_for_selector('[data-state="waiting"]', timeout=5000)
        check_in("정적 환경: 대기 안내", sp.inner_text("#result"), "국세청 실시간 조회 연동 대기 중입니다")
        check("정적 환경: 가짜 결과 없음", sp.locator(".result-card").count(), 0)
        sp.close()
        static_httpd.shutdown()

        b.close()

    print("\n" + "=" * 60)
    print(f"검사 {checks}건 · 실패 {len(fails)}건")
    if fails:
        for f in fails:
            print("  - " + f)
    print("스크린샷:", SHOTS)
    return 0 if not fails else 1


if __name__ == "__main__":
    sys.exit(main())
