#!/usr/bin/env python3
"""실연동 검증 — 공공데이터포털 서비스키로 국세청 상태조회를 실제 호출한다.

키는 환경변수 DATA_GO_KR_API_KEY 로만 쓰고, 값을 출력하거나 파일에 쓰지 않는다.

실행:
    LD_LIBRARY_PATH=/workspace/.libs/usr/lib/x86_64-linux-gnu python3 tools/verify_live.py

하는 일
  1) tools/dev_server.py 의 프록시 로직으로 /api/biz-status 를 호출해 실데이터 확인
     (배포본은 같은 계약을 functions/api/biz-status.js 로 구현)
  2) 브라우저에서 실제 화면 조작 → 결과 카드 렌더링 확인 + 스크린샷
  3) 체크섬 오류 입력이 400 BAD_INPUT 으로 막히는지 확인
"""
import json
import os
import pathlib
import socketserver
import sys
import threading
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import dev_server  # noqa: E402

SHOTS = ROOT / "screenshots"
SAMPLE_BIZ_NO = "1248100998"  # 공공데이터포털 문서에 실린 공개 예시 번호
fails = []


def check(name, ok, detail=""):
    print(("  PASS " if ok else "  FAIL ") + name + (" · " + str(detail) if detail else ""))
    if not ok:
        fails.append(name)


def serve():
    socketserver.ThreadingTCPServer.allow_reuse_address = True
    import functools
    handler = functools.partial(dev_server.Handler, directory=str(ROOT))
    httpd = socketserver.ThreadingTCPServer(("127.0.0.1", 0), handler)
    httpd.daemon_threads = True
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd


def post_json(url, payload):
    req = urllib.request.Request(url, data=json.dumps(payload).encode(),
                                 headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=20) as res:
            return res.status, json.loads(res.read().decode())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode() or "{}")


def main():
    key = os.environ["DATA_GO_KR_API_KEY"]
    check("서비스키 로드", bool(key), f"{len(key)}자")
    httpd = serve()
    base = f"http://127.0.0.1:{httpd.server_address[1]}"

    print("\n[1] /api/biz-status 실호출 (프록시 경유)")
    status, body = post_json(base + "/api/biz-status", {"b_no": SAMPLE_BIZ_NO})
    check("HTTP 200", status == 200, status)
    if body.get("ok"):
        d = body["data"]
        check("source=nts", body.get("source") == "nts", body.get("source"))
        check("국세청 등록", d["registered"] is True)
        check("영업 상태 코드", d["status"]["code"] in ("01", "02", "03"),
              f'{d["status"]["code"]} {d["status"]["label"]}')
        check("과세유형 표기", bool(d["taxType"]["label"]), d["taxType"]["label"])
        print("        실데이터:", json.dumps({k: d[k] for k in ("b_no", "registered", "status", "taxType", "closedOn")},
                                            ensure_ascii=False))
    else:
        check("실호출 성공", False, f'{body.get("code")} {body.get("message")}')

    print("\n[2] 체크섬 오류 차단")
    status, body = post_json(base + "/api/biz-status", {"b_no": "1248100997"})
    check("HTTP 400", status == 400, status)
    check("code=BAD_INPUT", body.get("code") == "BAD_INPUT", body.get("code"))

    print("\n[3] 브라우저 실조회 화면")
    from playwright.sync_api import sync_playwright
    SHOTS.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        b = p.chromium.launch(args=["--no-sandbox"])
        ctx = b.new_context(viewport={"width": 1440, "height": 1000}, device_scale_factor=2)
        pg = ctx.new_page()
        errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.goto(base + "/", wait_until="domcontentloaded")
        pg.wait_for_function("window.__BIZ && window.__BIZ.ready", timeout=8000)
        pg.add_style_tag(content="html{scroll-behavior:auto !important}")
        pg.evaluate("document.querySelectorAll('.reveal').forEach(e => e.classList.add('in'))")
        pg.fill("#biz-input", SAMPLE_BIZ_NO)
        pg.click("#lookup-btn")
        pg.wait_for_selector(".result-card", timeout=20000)
        pill = pg.inner_text(".result-card .pill")
        text = pg.inner_text(".result-card")
        check("결과 카드 표시", True, pill)
        check("국세청 실제 결과 문구", any(k in text for k in ("계속사업자", "휴업자", "폐업자")), pill)
        check("출처 표기", "국세청 사업자등록정보 상태조회" in text)
        check("JS 오류 없음", errs == [], errs)
        pg.locator("#lookup").scroll_into_view_if_needed()
        pg.wait_for_timeout(400)
        pg.screenshot(path=str(SHOTS / "10-pc-live-result.png"))
        pg.screenshot(path=str(SHOTS / "11-pc-live-full.png"), full_page=True)

        m = b.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2, is_mobile=True, has_touch=True)
        mp = m.new_page()
        mp.goto(base + "/", wait_until="domcontentloaded")
        mp.wait_for_function("window.__BIZ && window.__BIZ.ready", timeout=8000)
        mp.add_style_tag(content="html{scroll-behavior:auto !important}")
        mp.evaluate("document.querySelectorAll('.reveal').forEach(e => e.classList.add('in'))")
        mp.fill("#biz-input", SAMPLE_BIZ_NO)
        mp.click("#lookup-btn")
        mp.wait_for_selector(".result-card", timeout=20000)
        mp.locator("#lookup").scroll_into_view_if_needed()
        mp.wait_for_timeout(400)
        mp.screenshot(path=str(SHOTS / "12-mobile-live-result.png"))
        b.close()

    print("\n" + "=" * 60)
    print(f"실연동 검증 실패 {len(fails)}건")
    for f in fails:
        print("  - " + f)
    return 0 if not fails else 1


if __name__ == "__main__":
    sys.exit(main())
