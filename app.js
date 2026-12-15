/* 사업자 안심체크 — 프런트엔드
 * 1) 사업자등록번호 체크섬 검사 → 국세청 상태조회(/api/biz-status) 실호출
 * 2) 업종·지역·창업연차·매출·연령·상황으로 2026년 지원사업 매칭
 * 데모/샘플 응답은 만들지 않습니다. 서버가 실제 국세청 결과를 주지 못하면 대기·오류 상태만 표시합니다.
 */
(function () {
  'use strict';

  var BIZ_API = '/api/biz-status';
  var DATA_URL = '/data/programs.json';

  var CATEGORY_LABEL = {
    loan: '융자·대출',
    grant: '보조금·사업화',
    market: '판로·마케팅',
    digital: '디지털 전환',
    employment: '고용·사회보험',
    tax: '세제·공제'
  };

  var SITUATION_LABEL = {
    normal: '정상 영업 중',
    decline: '매출이 줄고 있음',
    closing: '폐업·재창업 준비 중'
  };

  var state = {
    data: null,
    lastBizNo: null,
    currentResult: null,
    matching: false
  };

  /* ---------------- 사업자등록번호 ---------------- */
  function digitsOnly(v) {
    return String(v || '').replace(/[^0-9]/g, '').slice(0, 10);
  }

  function formatBizNo(v) {
    var d = digitsOnly(v);
    if (d.length <= 3) return d;
    if (d.length <= 5) return d.slice(0, 3) + '-' + d.slice(3);
    return d.slice(0, 3) + '-' + d.slice(3, 5) + '-' + d.slice(5);
  }

  /** 국세청 사업자등록번호 체크섬 */
  function isValidBizNo(v) {
    var d = digitsOnly(v);
    if (d.length !== 10) return false;
    var weights = [1, 3, 7, 1, 3, 7, 1, 3, 5];
    var sum = 0;
    for (var i = 0; i < 9; i++) sum += Number(d[i]) * weights[i];
    sum += Math.floor((Number(d[8]) * 5) / 10);
    return (10 - (sum % 10)) % 10 === Number(d[9]);
  }

  /* ---------------- 상태조회 ---------------- */
  function setError(msg) {
    var el = document.getElementById('biz-error');
    var input = document.getElementById('biz-input');
    if (!el) return;
    if (msg) {
      el.textContent = msg;
      el.hidden = false;
      input.setAttribute('aria-invalid', 'true');
    } else {
      el.textContent = '';
      el.hidden = true;
      input.removeAttribute('aria-invalid');
    }
  }

  function resultEl() {
    return document.getElementById('result');
  }

  function renderLoading(bizNo) {
    resultEl().innerHTML =
      '<div class="state-card"><div class="loading-bar"><span class="spinner" aria-hidden="true"></span>' +
      '<span>국세청에 ' + formatBizNo(bizNo) + ' 상태를 조회하고 있습니다…</span></div></div>';
  }

  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }

  function dateKo(v) {
    if (!v || !/^[0-9]{8}$/.test(v)) return v || '-';
    return v.slice(0, 4) + '.' + v.slice(4, 6) + '.' + v.slice(6, 8);
  }

  function waitingState(bizNo, detail) {
    return '' +
      '<div class="state-card" data-state="waiting">' +
      '  <div class="state-top">' +
      '    <span class="state-icon info" aria-hidden="true">i</span>' +
      '    <div>' +
      '      <h3>국세청 실시간 조회 연동 대기 중입니다</h3>' +
      '      <p>지금은 공공데이터포털 서비스키가 설정되지 않아 실제 국세청 조회가 연결되지 않았습니다. ' +
      '키가 등록되면 <strong>' + formatBizNo(bizNo) + '</strong> 번호의 결과가 바로 이 자리에 표시됩니다.</p>' +
      (detail ? '<p class="state-detail">' + esc(detail) + '</p>' : '') +
      '    </div>' +
      '  </div>' +
      '  <ul>' +
      '    <li>연결되면 표시되는 값: 영업 상태(계속·휴업·폐업), 과세유형, 폐업일</li>' +
      '    <li>결과를 임의로 만들어 보여 주지 않습니다. 실제 조회만 표시합니다.</li>' +
      '    <li>지금 바로 확인하려면 홈택스의 사업자등록상태조회를 이용하세요.</li>' +
      '  </ul>' +
      '  <div class="state-actions">' +
      '    <a class="btn btn-ghost btn-sm" href="https://www.hometax.go.kr" target="_blank" rel="noopener">홈택스에서 직접 확인</a>' +
      '    <button class="btn btn-ghost btn-sm" type="button" data-retry="' + esc(bizNo) + '">다시 시도</button>' +
      '  </div>' +
      '</div>';
  }

  function errorState(bizNo, message) {
    return '' +
      '<div class="state-card" data-state="error">' +
      '  <div class="state-top">' +
      '    <span class="state-icon bad" aria-hidden="true">!</span>' +
      '    <div>' +
      '      <h3>조회하지 못했습니다</h3>' +
      '      <p>' + esc(message || '잠시 후 다시 시도해 주세요.') + '</p>' +
      '    </div>' +
      '  </div>' +
      '  <div class="state-actions">' +
      '    <button class="btn btn-primary btn-sm" type="button" data-retry="' + esc(bizNo) + '">다시 조회</button>' +
      '    <a class="btn btn-ghost btn-sm" href="https://www.hometax.go.kr" target="_blank" rel="noopener">홈택스에서 확인</a>' +
      '  </div>' +
      '</div>';
  }

  function pillFor(data) {
    if (!data.registered) return '<span class="pill pill-bad">미등록</span>';
    if (data.status.code === '01') return '<span class="pill pill-ok">' + esc(data.status.label) + '</span>';
    if (data.status.code === '02') return '<span class="pill pill-warn">' + esc(data.status.label) + '</span>';
    if (data.status.code === '03') return '<span class="pill pill-bad">' + esc(data.status.label) + '</span>';
    return '<span class="pill pill-neutral">' + esc(data.status.label) + '</span>';
  }

  function noteFor(data) {
    if (!data.registered) {
      return '<div class="result-note"><strong>국세청에 등록되지 않은 번호입니다.</strong> 번호 오타이거나, 사업자등록증이 위조·폐업 후 말소된 경우일 수 있습니다. 신규 개업은 반영에 1~2일 걸릴 수 있으니 홈택스 진위확인으로 한 번 더 확인하세요.</div>';
    }
    if (data.status.code === '03') {
      return '<div class="result-note"><strong>폐업 사업자입니다' + (data.closedOn ? ' (폐업일 ' + dateKo(data.closedOn) + ')' : '') + '.</strong> 폐업 이후 발급된 세금계산서는 매입세액 공제가 어려울 수 있습니다. 신규 거래·선급금 지급 전에 계약 상대를 다시 확인하세요.</div>';
    }
    if (data.status.code === '02') {
      return '<div class="result-note"><strong>휴업 중인 사업자입니다.</strong> 휴업 기간에는 정상 영업과 세금계산서 발급이 어렵습니다. 재개 예정일과 계약 이행 일정을 서면으로 확인하세요.</div>';
    }
    return '';
  }

  function checklistFor(data) {
    var common = [];
    var taxCode = (data.taxType && data.taxType.code) || '';
    var statusCode = data.registered ? data.status.code : '';

    if (!data.registered) {
      common = [
        '사업자등록증 사본과 국세청 진위확인(대표자명·개업일)으로 번호를 다시 대조하세요',
        '신규 개업이라면 1~2일 뒤 다시 조회해 보세요',
        '계약·선급금 지급은 등록이 확인된 뒤로 미루는 것이 안전합니다'
      ];
      return common;
    }

    if (statusCode === '03' || statusCode === '02') {
      common = [
        '폐업·휴업 사실을 계약 담당자에게 서면으로 확인하고 답을 남기세요',
        '선급금은 보증보험·에스크로 등 안전장치를 두고 지급하세요',
        '기존에 받은 세금계산서의 매입세액 공제 가능 여부를 세무사에게 확인하세요'
      ];
    } else if (taxCode === '01') {
      common = [
        '계약서의 상호·대표자명·사업자등록번호가 사업자등록증과 같은지 대조하세요',
        '세금계산서 발급이 가능한 일반과세자입니다 — 부가세 포함 여부를 계약서에 명시하세요',
        '입금 계좌 예금주가 사업자명(또는 대표자명)과 같은지 확인하세요',
        '거래 금액이 크면 납세증명서로 국세·지방세 체납이 없는지 확인하세요'
      ];
    } else if (taxCode === '02' || taxCode === '07') {
      common = [
        '간이과세자입니다 — 세금계산서 대신 영수증·계산서가 발급될 수 있습니다' +
          (taxCode === '07' ? ' (세금계산서 발급사업자로 등록되어 발급은 가능)' : ''),
        '부가세 포함 여부와 발급 서류 종류를 계약서에 적어 두세요',
        '입금 계좌 예금주가 사업자명과 같은지 확인하세요'
      ];
    } else if (taxCode === '04' || taxCode === '05' || taxCode === '06') {
      common = [
        '면세사업자·단체입니다 — 세금계산서 대신 계산서가 발급됩니다',
        '계약서에 발급 서류와 정산 방식을 명시하세요',
        '입금 계좌 예금주가 사업자명(또는 단체명)과 같은지 확인하세요'
      ];
    } else {
      common = [
        '과세유형을 계약 담당자에게 확인하고 발급 서류를 정하세요',
        '계약서의 상호·대표자명이 사업자등록증과 같은지 대조하세요'
      ];
    }
    return common;
  }

  function renderResult(payload, bizNo) {
    var data = payload.data;
    var items = [
      ['영업 상태', data.status.label + (data.status.code ? ' (' + data.status.code + ')' : '')],
      ['과세유형', data.taxType.label]
    ];
    if (data.closedOn) items.push(['폐업일', dateKo(data.closedOn)]);
    if (data.taxTypeChangedOn) items.push(['최근 과세유형 전환일', dateKo(data.taxTypeChangedOn)]);
    if (data.invoiceApplyFrom) items.push(['세금계산서 적용일', dateKo(data.invoiceApplyFrom)]);

    var kv = items.map(function (it) {
      return '<dl class="kv"><dt>' + esc(it[0]) + '</dt><dd>' + esc(it[1]) + '</dd></dl>';
    }).join('');

    var checks = checklistFor(data).map(function (c, i) {
      var id = 'chk-' + i;
      return '<li><input type="checkbox" id="' + id + '"><label for="' + id + '">' + esc(c) + '</label></li>';
    }).join('');

    var fetched = payload.fetchedAt ? new Date(payload.fetchedAt) : new Date();
    var fetchedText = isNaN(fetched.getTime()) ? '' :
      fetched.toLocaleString('ko-KR', { year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit' });

    resultEl().innerHTML = '' +
      '<div class="result-card" data-state="ok">' +
      '  <div class="result-head">' +
      '    <div>' +
      '      <div class="result-bizno">' + formatBizNo(bizNo) + '</div>' +
      '      <div class="result-title">국세청 등록 상태</div>' +
      '    </div>' +
      pillFor(data) +
      '  </div>' +
      '  <div class="result-grid">' + kv + '</div>' +
      noteFor(data) +
      '  <div class="checklist">' +
      '    <h4>거래 전 체크리스트</h4>' +
      '    <p class="cl-sub">지금 확인한 상태를 기준으로 준비할 항목입니다. 체크 상태는 저장하지 않습니다.</p>' +
      '    <ul>' + checks + '</ul>' +
      '  </div>' +
      '  <div class="result-foot">' +
      '    <span class="src-line">출처: 국세청 사업자등록정보 상태조회' + (payload.cached ? ' (캐시)' : '') + '</span>' +
      '    <span>' + (fetchedText ? '조회 ' + esc(fetchedText) : '') + ' · 자료는 국세청 기준 30분 주기 갱신</span>' +
      '  </div>' +
      '</div>';
  }

  function lookup(bizNo) {
    var digits = digitsOnly(bizNo);
    state.lastBizNo = digits;
    setError('');

    if (digits.length !== 10) {
      setError('사업자등록번호는 숫자 10자리입니다.');
      return;
    }
    if (!isValidBizNo(digits)) {
      setError('번호 형식이 맞지 않습니다. 체크섬 검사에서 걸렸습니다 — 사업자등록증의 번호를 다시 확인해 주세요.');
      return;
    }

    renderLoading(digits);
    var btn = document.getElementById('lookup-btn');
    if (btn) { btn.disabled = true; btn.textContent = '조회 중…'; }

    fetch(BIZ_API, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ b_no: digits })
    }).then(function (res) {
      return res.text().then(function (text) {
        var body = null;
        try { body = JSON.parse(text); } catch (e) { body = null; }
        return { status: res.status, body: body, raw: text };
      });
    }).then(function (r) {
      if (r.body && r.body.ok) {
        state.currentResult = r.body;
        renderResult(r.body, digits);
        return;
      }
      if (r.body && r.body.code === 'NO_KEY') {
        resultEl().innerHTML = waitingState(digits, '');
        return;
      }
      if (!r.body) {
        // Pages Functions가 없는 정적 미리보기(또는 게이트웨이 오류)
        resultEl().innerHTML = waitingState(digits, '이 환경에서는 /api/biz-status 프록시가 응답하지 않았습니다(HTTP ' + r.status + ').');
        return;
      }
      resultEl().innerHTML = errorState(digits, r.body.message);
    }).catch(function () {
      resultEl().innerHTML = waitingState(digits, '네트워크에서 /api/biz-status에 연결하지 못했습니다.');
    }).then(function () {
      if (btn) { btn.disabled = false; btn.textContent = '조회하기'; }
    });
  }

  /* ---------------- 지원금 매칭 ---------------- */
  function fillSelects(data) {
    var ind = document.getElementById('f-industry');
    var reg = document.getElementById('f-region');
    if (ind && !ind.options.length) {
      data.industries.forEach(function (i) {
        var o = document.createElement('option');
        o.value = i.id;
        o.textContent = i.label;
        ind.appendChild(o);
      });
    }
    if (reg && !reg.options.length) {
      data.regions.forEach(function (r) {
        var o = document.createElement('option');
        o.value = r.id;
        o.textContent = r.label;
        reg.appendChild(o);
      });
    }
  }

  function readInput() {
    var yearsRaw = (document.getElementById('f-years') || {}).value || '24';
    var ageRaw = (document.getElementById('f-age') || {}).value || '39';
    return {
      industry: (document.getElementById('f-industry') || {}).value || 'food',
      region: (document.getElementById('f-region') || {}).value || 'seoul',
      isPre: yearsRaw === 'pre',
      months: yearsRaw === 'pre' ? 0 : Number(yearsRaw),
      revenue: Number((document.getElementById('f-revenue') || {}).value || 20000),
      age39: ageRaw === '39',
      situation: (document.getElementById('f-situation') || {}).value || 'normal'
    };
  }

  function yearsKo(months) {
    if (months < 12) return '1년 미만';
    return Math.round(months / 12) + '년';
  }

  function evaluate(program, input, data) {
    var fails = [];
    var conds = (program.soft || []).slice();
    var industry = data.industries.filter(function (i) { return i.id === input.industry; })[0];
    var region = data.regions.filter(function (r) { return r.id === input.region; })[0];
    var hard = program.hard || {};

    if (hard.requireBusiness && input.isPre) {
      fails.push('사업자등록 전(예비창업)이라 신청 대상이 아닙니다 — 사업자등록 후 신청할 수 있습니다.');
    }
    if (hard.requireNoBusiness && !input.isPre) {
      fails.push('이미 사업자등록이 있어 대상이 아닙니다(예비창업자 전용 사업).');
    }
    if (hard.ageMax && !input.age39) {
      fails.push('대표자 만 ' + hard.ageMax + '세 이하가 대상입니다.');
    }
    if (hard.yearsMaxMonths && !input.isPre && input.months > hard.yearsMaxMonths) {
      fails.push('창업 ' + Math.round(hard.yearsMaxMonths / 12) + '년 이내 기업이 대상입니다(현재 ' + yearsKo(input.months) + ').');
    }
    if (hard.situations && hard.situations.indexOf(input.situation) === -1) {
      if (input.situation === 'closing') {
        fails.push('휴·폐업·재창업 준비 단계에서는 신청이 제한됩니다(정상 영업 중인 사업자 대상).');
      } else if (input.situation === 'normal' && hard.situations.indexOf('decline') !== -1 && hard.situations.indexOf('normal') === -1) {
        fails.push('매출 감소 등 경영애로가 확인돼야 신청할 수 있습니다.');
      } else if (input.situation === 'decline' && hard.situations.indexOf('closing') !== -1 && hard.situations.indexOf('decline') === -1) {
        fails.push('폐업(예정) 사업자가 대상입니다.');
      } else {
        fails.push('지금 상황(' + SITUATION_LABEL[input.situation] + ')에서는 대상이 아닙니다.');
      }
    }
    // 소상공인 자격(업종별 소기업 매출 기준) — 예비창업은 판정하지 않음
    if (industry && !input.isPre && input.revenue > industry.smallMax) {
      fails.push('연매출이 ' + industry.label + ' 소기업 기준(' + (industry.smallMax / 10000) + '억원)을 넘어 소상공인에 해당하지 않습니다.');
    }

    var level = fails.length ? 'off' : (program.needsCheck ? 'cond' : 'fit');
    var bonus = '';
    if (program.regionNote && region && !region.metro) {
      bonus = program.regionNote;
    }
    return { program: program, fails: fails, conds: conds, level: level, bonus: bonus };
  }

  function cardHtml(m) {
    var p = m.program;
    var cat = p.category || 'grant';
    var terms = (p.terms || []).map(function (t) { return '<li>' + esc(t) + '</li>'; }).join('');
    var conds = m.conds.length
      ? '<div class="conds"><div class="conds-title">확인할 요건</div><ul>' +
        m.conds.map(function (c) { return '<li>' + esc(c) + '</li>'; }).join('') + '</ul></div>'
      : '';
    var badge = m.level === 'off'
      ? '<span class="tag">대상 아님</span>'
      : (m.level === 'fit' ? '<span class="qual-badge ok">지금 신청 검토</span>' : '<span class="qual-badge ok" style="background:#fdf3e3;color:#b45309">요건 확인 필요</span>');
    var schedState = p.scheduleState || 'closed';
    var schedLabel = { open: '상시', cycle: '분기·회차', closed: '2026년 마감' }[schedState] || '공고 확인';

    return '' +
      '<article class="card ' + m.level + '" data-program="' + esc(p.id) + '" data-level="' + m.level + '">' +
      '  <div class="card-top">' +
      '    <span class="tag ' + cat + '">' + esc(CATEGORY_LABEL[cat] || '지원사업') + '</span>' +
      badge +
      '  </div>' +
      '  <h3>' + esc(p.name) + '</h3>' +
      '  <p class="org">' + esc(p.org) + '</p>' +
      '  <p class="headline">' + esc(p.headline) + '</p>' +
      '  <p class="amount">' + esc(p.amount) + '</p>' +
      '  <ul class="terms">' + terms + '</ul>' +
      (m.bonus ? '<p class="reason" style="color:#0f766e">' + esc(m.bonus) + ' 적용 지역입니다</p>' : '') +
      conds +
      (m.fails.length ? '<p class="reason">' + m.fails.map(esc).join('<br>') + '</p>' : '') +
      '  <div class="card-foot">' +
      '    <span class="sched"><span class="badge ' + schedState + '">' + schedLabel + '</span>' + esc(p.schedule) + '</span>' +
      '    <a class="btn btn-ghost btn-sm" href="' + esc(p.url) + '" target="_blank" rel="noopener">' + esc(p.urlLabel || '공식 사이트') + '</a>' +
      '  </div>' +
      '</article>';
  }

  function runMatch() {
    if (!state.data) return;
    var input = readInput();
    var results = state.data.programs.map(function (p) { return evaluate(p, input, state.data); });

    var order = { fit: 0, cond: 1, off: 2 };
    var catOrder = { loan: 0, grant: 1, market: 2, digital: 3, employment: 4, tax: 5 };
    results.sort(function (a, b) {
      if (order[a.level] !== order[b.level]) return order[a.level] - order[b.level];
      if (catOrder[a.program.category] !== catOrder[b.program.category]) return catOrder[a.program.category] - catOrder[b.program.category];
      return a.program.name.localeCompare(b.program.name, 'ko');
    });

    var fit = results.filter(function (r) { return r.level !== 'off'; });
    var off = results.filter(function (r) { return r.level === 'off'; });
    var industry = state.data.industries.filter(function (i) { return i.id === input.industry; })[0];
    var region = state.data.regions.filter(function (r) { return r.id === input.region; })[0];

    var qualOk = input.isPre || (industry && input.revenue <= industry.smallMax);
    var summary = document.getElementById('match-summary');
    summary.innerHTML = '' +
      '<span class="count">신청 가능성이 있는 사업 <b>' + fit.length + '</b>개</span>' +
      '<span class="meta">' + esc(industry ? industry.label : '') + ' · ' + esc(region ? region.label : '') + ' · ' +
      (input.isPre ? '예비창업' : '창업 ' + yearsKo(input.months)) + ' · 연매출 ' + (input.revenue >= 10000 ? (input.revenue / 10000) + '억원 이하' : '1억원 미만') +
      ' 기준</span>' +
      (input.isPre
        ? '<span class="qual-badge ok">예비창업</span>'
        : (qualOk
          ? '<span class="qual-badge ok">소상공인 기준 충족</span>'
          : '<span class="qual-badge no">소상공인 기준 초과</span>'));

    document.getElementById('match-list').innerHTML = fit.map(cardHtml).join('') ||
      '<div class="state-card"><p>지금 조건에 맞는 사업이 없습니다. 창업연차나 상황을 바꿔 보세요.</p></div>';

    var box = document.getElementById('excluded-box');
    if (off.length) {
      box.hidden = false;
      document.getElementById('excluded-summary').textContent = '이번 조건에서는 해당되지 않는 사업 ' + off.length + '개 보기';
      document.getElementById('excluded-list').innerHTML = off.map(cardHtml).join('');
    } else {
      box.hidden = true;
    }
  }

  /* ---------------- 초기화 ---------------- */
  function initLookup() {
    var input = document.getElementById('biz-input');
    var form = document.getElementById('lookup-form');
    if (!input || !form) return;

    input.addEventListener('input', function () {
      var pos = input.selectionStart;
      var before = input.value.length;
      input.value = formatBizNo(input.value);
      var after = input.value.length;
      if (pos != null) input.setSelectionRange(pos + (after - before), pos + (after - before));
      if (input.value.length === 12) setError('');
    });
    input.addEventListener('keydown', function (e) {
      if (e.key === 'Enter') {
        e.preventDefault();
        form.requestSubmit ? form.requestSubmit() : form.dispatchEvent(new Event('submit', { cancelable: true }));
      }
    });
    form.addEventListener('submit', function (e) {
      e.preventDefault();
      lookup(input.value);
    });
    document.addEventListener('click', function (e) {
      var t = e.target.closest('[data-retry]');
      if (t) lookup(t.getAttribute('data-retry'));
    });
  }

  function initMatch() {
    var form = document.getElementById('match-form');
    if (!form) return;
    form.addEventListener('change', runMatch);
  }

  function initAds() {
    var slots = document.querySelectorAll('.ad-slot');
    if (!slots.length) return;
    Array.prototype.forEach.call(slots, function (slot) {
      var ins = slot.querySelector('ins.adsbygoogle');
      if (!ins) return;
      function check() {
        var status = ins.getAttribute('data-ad-status');
        if (status === 'filled') { slot.classList.remove('is-empty'); return; }
        var iframe = ins.querySelector('iframe');
        var filled = !!(iframe && iframe.getBoundingClientRect().height > 20);
        if (status === 'unfilled' || !filled) {
          slot.classList.add('is-empty');
        } else {
          slot.classList.remove('is-empty');
        }
      }
      try {
        new MutationObserver(check).observe(ins, { attributes: true, attributeFilter: ['data-ad-status'] });
      } catch (e) { /* noop */ }
      setTimeout(check, 2500);
      setTimeout(check, 6000);
    });
  }

  function initReveal() {
    var els = document.querySelectorAll('.reveal');
    if (!('IntersectionObserver' in window)) {
      els.forEach(function (el) { el.classList.add('in'); });
      return;
    }
    var io = new IntersectionObserver(function (entries) {
      entries.forEach(function (en) {
        if (en.isIntersecting) { en.target.classList.add('in'); io.unobserve(en.target); }
      });
    }, { rootMargin: '0px 0px -40px 0px' });
    els.forEach(function (el) { io.observe(el); });
  }

  function init() {
    initLookup();
    initMatch();
    initReveal();
    initAds();

    fetch(DATA_URL).then(function (r) { return r.json(); }).then(function (data) {
      state.data = data;
      fillSelects(data);
      runMatch();
      window.__BIZ.ready = true;
    }).catch(function () {
      var s = document.getElementById('match-summary');
      if (s) s.textContent = '지원사업 목록을 불러오지 못했습니다. 새로고침해 주세요.';
    });
  }

  window.__BIZ = {
    ready: false,
    digitsOnly: digitsOnly,
    formatBizNo: formatBizNo,
    isValidBizNo: isValidBizNo,
    readInput: readInput,
    evaluate: function () { return state.data.programs.map(function (p) { return evaluate(p, readInput(), state.data); }); },
    state: state
  };

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
