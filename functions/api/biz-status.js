/**
 * 사업자등록 상태조회 프록시 — Cloudflare Pages Functions
 *
 * 국세청_사업자등록정보 진위확인 및 상태조회 서비스(공공데이터포털 15081808)의
 * 상태조회(status) 오퍼레이션만 사용합니다. 샘플·데모 응답은 만들지 않습니다.
 *
 * 필요한 환경변수 (Cloudflare Pages > Settings > Environment variables)
 *   DATA_GO_KR_API_KEY = 공공데이터포털에서 발급받은 서비스키
 *
 * 요청   POST /api/biz-status   { "b_no": "1234567890" }   (하이픈 허용)
 * 응답   200 { ok:true, source:"nts", data:{...} }
 *        400 { ok:false, code:"BAD_INPUT" }
 *        503 { ok:false, code:"NO_KEY" }        키 미설정 — 실시간 연동 대기
 *        502 { ok:false, code:"AUTH"|"UPSTREAM" }
 *        504 { ok:false, code:"TIMEOUT" }
 */

const NTS_ENDPOINT = 'https://api.odcloud.kr/api/nts-businessman/v1/status';

const STATUS_LABEL = { '01': '계속사업자', '02': '휴업자', '03': '폐업자' };

const TAX_TYPE_LABEL = {
  '01': '부가가치세 일반과세자',
  '02': '부가가치세 간이과세자',
  '03': '부가가치세 과세특례자',
  '04': '부가가치세 면세사업자',
  '05': '수익사업을 영위하지 않는 비영리법인·국가기관 등',
  '06': '고유번호가 부여된 단체',
  '07': '부가가치세 간이과세자(세금계산서 발급사업자)'
};

function json(body, status = 200, extraHeaders = {}) {
  return new Response(JSON.stringify(body), {
    status,
    headers: {
      'Content-Type': 'application/json; charset=utf-8',
      'Cache-Control': 'no-store',
      ...extraHeaders
    }
  });
}

/** 사업자등록번호 체크섬 (국세청 번호 부여 규칙) */
export function isValidBizNo(raw) {
  const digits = String(raw || '').replace(/[^0-9]/g, '');
  if (digits.length !== 10) return false;
  const d = digits.split('').map(Number);
  const weights = [1, 3, 7, 1, 3, 7, 1, 3, 5];
  let sum = 0;
  for (let i = 0; i < 9; i++) sum += d[i] * weights[i];
  sum += Math.floor((d[8] * 5) / 10);
  return (10 - (sum % 10)) % 10 === d[9];
}

function encodeKey(key) {
  // 공공데이터포털은 Encoding 키와 Decoding 키를 함께 준다. 이미 인코딩된 키(% 포함)는 그대로 쓴다.
  return key.includes('%') ? key : encodeURIComponent(key);
}

function normalize(item) {
  const statusCd = (item.b_stt_cd || '').trim();
  const statusText = (item.b_stt || '').trim();
  const taxCd = (item.tax_type_cd || '').trim();
  const taxText = (item.tax_type || '').trim();
  const registered = Boolean(statusCd);

  return {
    b_no: (item.b_no || '').replace(/[^0-9]/g, ''),
    registered,
    status: registered
      ? { code: statusCd, label: STATUS_LABEL[statusCd] || statusText || '확인 불가' }
      : { code: '', label: '국세청 미등록' },
    taxType: registered
      ? { code: taxCd, label: TAX_TYPE_LABEL[taxCd] || taxText || '확인 불가' }
      : { code: '', label: taxText || '국세청에 등록되지 않은 사업자등록번호입니다' },
    closedOn: (item.end_dt || '').trim() || null,
    taxTypeChangedOn: (item.tax_type_change_dt || '').trim() || null,
    invoiceApplyFrom: (item.invoice_apply_dt || '').trim() || null,
    previousTaxType: (item.rbf_tax_type_cd && item.rbf_tax_type_cd !== '99')
      ? (item.rbf_tax_type || null)
      : null
  };
}

/**
 * 조회 본체. 테스트에서 가짜 fetch를 넣어 검증할 수 있도록 분리했습니다.
 * @returns {Promise<{status:number, body:object}>}
 */
export async function runStatusLookup({ bNo, apiKey, fetchImpl = fetch, timeoutMs = 8000 }) {
  const digits = String(bNo || '').replace(/[^0-9]/g, '');

  if (!isValidBizNo(digits)) {
    return { status: 400, body: { ok: false, code: 'BAD_INPUT', message: '사업자등록번호 10자리를 확인해 주세요.' } };
  }
  if (!apiKey) {
    return {
      status: 503,
      body: {
        ok: false,
        code: 'NO_KEY',
        message: '국세청 실시간 조회 연동 대기 중입니다. 관리자가 공공데이터포털 서비스키를 등록하면 바로 조회됩니다.'
      }
    };
  }

  const url = `${NTS_ENDPOINT}?serviceKey=${encodeKey(apiKey)}&returnType=JSON`;
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);

  let res;
  try {
    res = await fetchImpl(url, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
      body: JSON.stringify({ b_no: [digits] }),
      signal: controller.signal
    });
  } catch (err) {
    clearTimeout(timer);
    const aborted = err && (err.name === 'AbortError' || controller.signal.aborted);
    return {
      status: aborted ? 504 : 502,
      body: {
        ok: false,
        code: aborted ? 'TIMEOUT' : 'UPSTREAM',
        message: aborted ? '국세청 응답이 늦어 조회를 마치지 못했습니다. 잠시 후 다시 시도해 주세요.' : '국세청 조회 서버에 연결하지 못했습니다. 잠시 후 다시 시도해 주세요.'
      }
    };
  }
  clearTimeout(timer);

  if (res.status === 401 || res.status === 403) {
    return { status: 502, body: { ok: false, code: 'AUTH', message: '공공데이터포털 서비스키가 거부되었습니다. 키 설정과 활용신청 상태를 확인해 주세요.' } };
  }
  if (res.status === 429) {
    return { status: 502, body: { ok: false, code: 'UPSTREAM', message: '국세청 조회 호출 한도를 넘었습니다. 잠시 후 다시 시도해 주세요.' } };
  }
  if (!res.ok) {
    return { status: 502, body: { ok: false, code: 'UPSTREAM', message: `국세청 조회가 실패했습니다(HTTP ${res.status}).` } };
  }

  let payload;
  try {
    payload = await res.json();
  } catch {
    return { status: 502, body: { ok: false, code: 'UPSTREAM', message: '국세청 응답을 읽지 못했습니다.' } };
  }

  if (payload && payload.status_code && payload.status_code !== 'OK') {
    return { status: 502, body: { ok: false, code: 'UPSTREAM', message: `국세청 응답 오류: ${payload.status_code}` } };
  }

  const item = Array.isArray(payload && payload.data) ? payload.data[0] : null;
  if (!item) {
    return { status: 502, body: { ok: false, code: 'UPSTREAM', message: '국세청 응답에 조회 결과가 없습니다.' } };
  }

  return {
    status: 200,
    body: {
      ok: true,
      source: 'nts',
      sourceName: '국세청 사업자등록정보 상태조회',
      fetchedAt: new Date().toISOString(),
      data: normalize(item)
    }
  };
}

export async function onRequestPost(context) {
  const { request, env } = context;

  let body;
  try {
    body = await request.json();
  } catch {
    return json({ ok: false, code: 'BAD_INPUT', message: '요청 형식이 올바르지 않습니다.' }, 400);
  }

  const bNo = String((body && body.b_no) || '').replace(/[^0-9]/g, '');
  const apiKey = String((env && env.DATA_GO_KR_API_KEY) || '').trim();

  // 같은 번호를 짧게 캐시해 호출 한도를 아낀다 (국세청 자료는 30분 주기 갱신).
  let cache = null;
  let cacheKey = null;
  try {
    if (typeof caches !== 'undefined' && caches.default && isValidForCache(bNo)) {
      cache = caches.default;
      cacheKey = new Request(`https://biz-check.internal/nts-status/${bNo}`, { method: 'GET' });
      const hit = await cache.match(cacheKey);
      if (hit) {
        const cached = await hit.json();
        return json({ ...cached, cached: true }, 200);
      }
    }
  } catch {
    cache = null;
  }

  const result = await runStatusLookup({ bNo, apiKey });

  if (result.status === 200 && cache && cacheKey) {
    try {
      await cache.put(
        cacheKey,
        new Response(JSON.stringify(result.body), {
          headers: { 'Content-Type': 'application/json; charset=utf-8', 'Cache-Control': 'public, max-age=300' }
        })
      );
    } catch {
      /* 캐시 실패는 조회 결과에 영향을 주지 않는다 */
    }
  }

  return json(result.body, result.status);
}

function isValidForCache(bNo) {
  return /^[0-9]{10}$/.test(bNo);
}

export async function onRequestGet() {
  return json({ ok: false, code: 'METHOD', message: 'POST로 조회해 주세요.' }, 405);
}
