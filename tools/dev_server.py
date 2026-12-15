#!/usr/bin/env python3
"""로컬 미리보기 서버 — 정적 파일 + /api/biz-status 실프록시

배포본의 프록시는 functions/api/biz-status.js (Cloudflare Pages Functions)입니다.
이 스크립트는 Node 없이 로컬에서 화면을 확인하려고 같은 계약(contract)을 파이썬으로 옮긴 것입니다.
샘플·데모 응답은 만들지 않습니다. 키가 없으면 503 NO_KEY만 돌려줍니다.

사용:
    export DATA_GO_KR_API_KEY='공공데이터포털 서비스키'
    python3 tools/dev_server.py 8080
    # 브라우저에서 http://127.0.0.1:8080
"""
import functools
import http.server
import json
import os
import pathlib
import socketserver
import sys
import urllib.error
import urllib.parse
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
NTS_ENDPOINT = "https://api.odcloud.kr/api/nts-businessman/v1/status"

STATUS_LABEL = {"01": "계속사업자", "02": "휴업자", "03": "폐업자"}
TAX_LABEL = {
    "01": "부가가치세 일반과세자",
    "02": "부가가치세 간이과세자",
    "03": "부가가치세 과세특례자",
    "04": "부가가치세 면세사업자",
    "05": "수익사업을 영위하지 않는 비영리법인·국가기관 등",
    "06": "고유번호가 부여된 단체",
    "07": "부가가치세 간이과세자(세금계산서 발급사업자)",
}


def is_valid_biz_no(raw: str) -> bool:
    d = [c for c in str(raw) if c.isdigit()]
    if len(d) != 10:
        return False
    weights = [1, 3, 7, 1, 3, 7, 1, 3, 5]
    total = sum(int(d[i]) * weights[i] for i in range(9))
    total += (int(d[8]) * 5) // 10
    return (10 - (total % 10)) % 10 == int(d[9])


def lookup(b_no: str, api_key: str) -> tuple[int, dict]:
    digits = "".join(c for c in str(b_no or "") if c.isdigit())
    if not is_valid_biz_no(digits):
        return 400, {"ok": False, "code": "BAD_INPUT", "message": "사업자등록번호 10자리를 확인해 주세요."}
    if not api_key:
        return 503, {
            "ok": False,
            "code": "NO_KEY",
            "message": "국세청 실시간 조회 연동 대기 중입니다. 관리자가 공공데이터포털 서비스키를 등록하면 바로 조회됩니다.",
        }

    key = api_key if "%" in api_key else urllib.parse.quote(api_key, safe="")
    req = urllib.request.Request(
        f"{NTS_ENDPOINT}?serviceKey={key}&returnType=JSON",
        data=json.dumps({"b_no": [digits]}).encode(),
        headers={"Content-Type": "application/json", "Accept": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=8) as res:
            payload = json.loads(res.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            return 502, {"ok": False, "code": "AUTH", "message": "공공데이터포털 서비스키가 거부되었습니다. 키 설정과 활용신청 상태를 확인해 주세요."}
        return 502, {"ok": False, "code": "UPSTREAM", "message": f"국세청 조회가 실패했습니다(HTTP {e.code})."}
    except Exception:
        return 502, {"ok": False, "code": "UPSTREAM", "message": "국세청 조회 서버에 연결하지 못했습니다. 잠시 후 다시 시도해 주세요."}

    if payload.get("status_code") and payload["status_code"] != "OK":
        return 502, {"ok": False, "code": "UPSTREAM", "message": f"국세청 응답 오류: {payload['status_code']}"}
    rows = payload.get("data") or []
    if not rows:
        return 502, {"ok": False, "code": "UPSTREAM", "message": "국세청 응답에 조회 결과가 없습니다."}

    item = rows[0]
    status_cd = (item.get("b_stt_cd") or "").strip()
    tax_cd = (item.get("tax_type_cd") or "").strip()
    registered = bool(status_cd)
    data = {
        "b_no": "".join(c for c in str(item.get("b_no", "")) if c.isdigit()),
        "registered": registered,
        "status": {
            "code": status_cd,
            "label": STATUS_LABEL.get(status_cd, (item.get("b_stt") or "확인 불가")) if registered else "국세청 미등록",
        },
        "taxType": {
            "code": tax_cd,
            "label": (TAX_LABEL.get(tax_cd) or item.get("tax_type") or "확인 불가") if registered
            else (item.get("tax_type") or "국세청에 등록되지 않은 사업자등록번호입니다"),
        },
        "closedOn": (item.get("end_dt") or "").strip() or None,
        "taxTypeChangedOn": (item.get("tax_type_change_dt") or "").strip() or None,
        "invoiceApplyFrom": (item.get("invoice_apply_dt") or "").strip() or None,
        "previousTaxType": None,
    }
    import datetime
    return 200, {
        "ok": True,
        "source": "nts",
        "sourceName": "국세청 사업자등록정보 상태조회",
        "fetchedAt": datetime.datetime.now(datetime.timezone.utc).isoformat().replace("+00:00", "Z"),
        "data": data,
    }


class Handler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, fmt, *args):
        sys.stderr.write("%s - %s\n" % (self.address_string(), fmt % args))

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def _json(self, status: int, body: dict):
        raw = json.dumps(body, ensure_ascii=False).encode("utf-8")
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
        try:
            body = json.loads(self.rfile.read(length).decode("utf-8") or "{}")
        except Exception:
            self._json(400, {"ok": False, "code": "BAD_INPUT", "message": "요청 형식이 올바르지 않습니다."})
            return
        status, payload = lookup(body.get("b_no", ""), os.environ.get("DATA_GO_KR_API_KEY", "").strip())
        self._json(status, payload)

    def do_GET(self):
        if self.path.split("?")[0] == "/api/biz-status":
            self._json(405, {"ok": False, "code": "METHOD", "message": "POST로 조회해 주세요."})
            return
        super().do_GET()


def main():
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8080
    socketserver.TCPServer.allow_reuse_address = True
    handler = functools.partial(Handler, directory=str(ROOT))
    with socketserver.TCPServer(("127.0.0.1", port), handler) as httpd:
        key_state = "설정됨" if os.environ.get("DATA_GO_KR_API_KEY") else "없음(조회 시 연동 대기 상태 표시)"
        print(f"http://127.0.0.1:{port}  ·  DATA_GO_KR_API_KEY {key_state}")
        httpd.serve_forever()


if __name__ == "__main__":
    main()
