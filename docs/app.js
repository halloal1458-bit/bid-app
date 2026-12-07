// 입찰전문요원 — 한 파일로 입찰 앱 / 설계공모 앱 / 개찰결과 화면 / PC 화면을 모두 그립니다.
// 각 HTML 이 window.APP = { mode: 'bid' | 'compe' | 'result', base: '' 또는 '../' } 를 먼저 정합니다.
(() => {
  const APP = Object.assign({ mode: 'bid', base: '' }, window.APP || {});
  const $ = (s) => document.querySelector(s);
  const store = {
    get(k, d) { try { return JSON.parse(localStorage.getItem(k)) ?? d; } catch { return d; } },
    set(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch {} },
  };
  const state = {
    items: [], runDate: '', cat: 'all', region: 'all', q: '',
    sort: store.get('sort-' + APP.mode, APP.mode === 'result' ? 'open' : 'close'),
    showClosed: APP.mode === 'result', stars: new Set(store.get('stars', [])),
  };
  const today = new Date(); today.setHours(0, 0, 0, 0);

  // 날짜만 있는 값(공고문에서 읽은 날짜 등)은 그날 23:59 마감으로 보고, 화면에는 시각을 쓰지 않음
  const parse = (s) => {
    if (!s) return null;
    const m = String(s).match(/(\d{4})-?(\d{2})-?(\d{2})(?:[ T]?(\d{2}):?(\d{2}))?/);
    if (!m) return null;
    const d = m[4] !== undefined ? new Date(+m[1], m[2] - 1, +m[3], +m[4], +m[5]) : new Date(+m[1], m[2] - 1, +m[3], 23, 59);
    d._dateOnly = m[4] === undefined;
    return d;
  };
  const dday = (d) => { if (!d) return null; const x = new Date(d); x.setHours(0, 0, 0, 0); return Math.round((x - today) / 864e5); };
  const dtxt = (n) => n === null ? '-' : n < 0 ? '지남' : n === 0 ? 'D-day' : `D-${n}`;
  const dcls = (n) => n === null || n < 0 ? '' : n <= 2 ? 'urgent' : n <= 5 ? 'soon' : '';
  const money = (n) => {
    if (!n) return '-';
    if (n >= 1e8) return (n / 1e8).toFixed(n >= 1e9 ? 1 : 2).replace(/\.?0+$/, '') + '억';
    return Math.round(n / 1e4).toLocaleString('ko-KR') + '만';
  };
  const won = (n) => (n ? Number(n).toLocaleString('ko-KR') + '원' : '-');
  const fmt = (d) => d ? `${d.getMonth() + 1}/${d.getDate()} ${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}` : '-';
  const md = (d) => d ? `${d.getMonth() + 1}/${d.getDate()}` : '-';
  const hm = (d) => `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`;
  // 마감 표시: 시각까지 따짐 (오늘 16:00 마감이면 16:00 지나면 '마감')
  const dlabel = (d) => {
    if (!d) return { t: '-', c: '' };
    if (d < new Date()) return { t: '마감', c: 'past' };
    const n = dday(d);
    return { t: n === 0 ? '오늘' : `D-${n}`, c: n <= 2 ? 'urgent' : n <= 5 ? 'soon' : '' };
  };
  const dateCell = (d) => { const l = dlabel(d); return d ? `<span class="dday ${l.c}">${l.t}</span> ${md(d)}${d._dateOnly ? '' : ' ' + hm(d)}` : '<span class="miss">정보 없음</span>'; };
  const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

  function toast(msg) {
    let t = $('.toast');
    if (!t) { t = document.createElement('div'); t.className = 'toast'; document.body.appendChild(t); }
    t.textContent = msg; t.classList.add('show');
    clearTimeout(t._h); t._h = setTimeout(() => t.classList.remove('show'), 1600);
  }
  async function copy(text, label) {
    try { await navigator.clipboard.writeText(String(text)); toast(`${label} 복사됨`); }
    catch { toast(String(text)); }
  }

  function enrich(x) {
    const now = new Date();
    x._close = parse(x.close); x._posted = parse(x.posted); x._open = parse(x.open);
    x._qual = parse(x.qualClose);
    x._compe = x.award ? x.award.startsWith('설계공모') : !!x.compe;
    const s = (x._compe && x.schedule) || {};
    x._reg = x._compe ? parse(x.rgstClose) : null;          // 나라장터 공식 참가등록마감
    x._regDoc = x._compe && !x._reg ? parse(s['참가등록']) : null;  // 공고문에서 읽은 추정값
    x._sub = parse(s['작품제출']);
    if (x._sub && x._open && x._sub - x._open > 2 * 864e5) x._sub = null;  // 작품제출이 개찰보다 한참 늦으면 잘못 읽은 값
    if (x._reg && x._open && x._reg > x._open) x._reg = null;            // 참가등록이 개찰보다 늦을 수 없음
    // 핵심 마감(정렬·D-day·알림 기준)
    const cands = x._compe ? [x._reg || x._regDoc || x._open] : [x._qual, x._close];
    const future = cands.filter((d) => d && d >= now).sort((a, b) => a - b);
    x._deadline = future[0] || cands.filter(Boolean).sort((a, b) => b - a)[0] || null;
    x._d = dday(x._deadline);
    const end = x._compe ? (x._reg || x._regDoc || x._open) : (x._close || x._open);
    x._closed = !!x.cancelled || (end ? end < now : false);
    x._new = x.firstSeen === state.runDate;
    x._local = x.region && x.region !== '전국';
    x._amount = x.price || x.budget || 0;
    x._next = x._closed ? null : x._deadline; x._nextLabel = '';
    return x;
  }

  // ---------------------------------------------------------------- 목록 고르기
  function base() {
    if (APP.mode === 'compe') return state.items.filter((x) => x._compe);
    if (APP.mode === 'result') return state.items.filter((x) => x.result);
    return state.items;
  }
  function isOpen(x) {
    if (APP.mode === 'result') return true;
    if (APP.mode === 'compe') return !x._closed;
    return !x._closed;
  }
  function visible() {
    const q = state.q.trim().toLowerCase();
    const arr = base().filter((x) => {
      if (!state.showClosed && !isOpen(x)) return false;
      if (state.cat === 'new' && !x._new) return false;
      if (state.cat === 'star' && !state.stars.has(x.no)) return false;
      if (!['all', 'new', 'star'].includes(state.cat) && !(x.cats || []).includes(state.cat)) return false;
      if (state.region === '전국' && x._local) return false;
      if (state.region === 'local' && !x._local) return false;
      if (q && !`${x.title} ${x.org} ${x.demand} ${x.no} ${x.result?.winner || ''}`.toLowerCase().includes(q)) return false;
      return true;
    });
    const far = 1e15, t = (d) => d?.getTime() ?? far;
    const sorters = {
      close: (a, b) => (!isOpen(a) - !isOpen(b)) || t(a._deadline) - t(b._deadline),
      posted: (a, b) => (b._posted?.getTime() ?? 0) - (a._posted?.getTime() ?? 0),
      price: (a, b) => b._amount - a._amount,
      open: (a, b) => ((b._open || b._close)?.getTime() ?? 0) - ((a._open || a._close)?.getTime() ?? 0),
    };
    return arr.sort(sorters[state.sort] || sorters.close);
  }

  // ---------------------------------------------------------------- 위쪽
  function renderSummary() {
    const all = base(), open = all.filter(isOpen);
    let cells;
    if (APP.mode === 'compe') {
      const reg = open.filter((x) => x._d !== null && x._d <= 3).length;
      cells = [['star', state.items.filter((x) => x._compe && state.stars.has(x.no)).length, '★ 관심 공모', 'hot'],
        ['all', open.length, '진행 중 공모', ''], ['soon', reg, '참가등록 마감 3일 이내', 'warn']];
    } else if (APP.mode === 'result') {
      const ours = all.filter((x) => x.bid?.amount && x.result?.plnprc);
      const ok = ours.filter((x) => x.result.verdict === '추천가가 낙찰가보다 낮고 하한 이상').length;
      cells = [['all', all.length, '개찰결과', ''], ['all', ours.length, '추천가 비교 가능', ''], ['all', ok, '추천가가 더 유리했던 공고', 'hot']];
    } else {
      cells = [['new', open.filter((x) => x._new).length, '오늘 새 공고', 'hot'], ['all', open.length, '진행 중', ''],
        ['soon', open.filter((x) => x._d !== null && x._d <= 2).length, '마감 2일 이내', 'warn']];
    }
    $('#summary').innerHTML = cells.map(([go, n, l, c]) => `<button class="stat ${c}" data-go="${go}"><b>${n}</b><span>${l}</span></button>`).join('');
  }

  function renderChips() {
    const pool = base().filter((x) => state.showClosed || isOpen(x));
    const counts = {};
    pool.forEach((x) => (x.cats || []).forEach((c) => (counts[c] = (counts[c] || 0) + 1)));
    const order = ['설계', '감리', '연구', '기타'];
    const cats = APP.mode === 'compe' ? [] : Object.keys(counts).sort((a, b) => ((order.indexOf(a) + 1 || 99) - (order.indexOf(b) + 1 || 99)));
    const chips = [['all', '전체', pool.length]];
    if (APP.mode !== 'result') chips.push(['new', '새 공고', pool.filter((x) => x._new).length]);
    cats.forEach((c) => chips.push([c, c, counts[c]]));
    chips.push(['star', '★ 관심', pool.filter((x) => state.stars.has(x.no)).length]);
    $('#cats').innerHTML = chips.map(([v, l, n]) => `<button class="chip ${state.cat === v ? 'on' : ''}" data-v="${esc(v)}">${esc(l)}<small>${n}</small></button>`).join('');
  }

  // ---------------------------------------------------------------- 카드 조각
  function tags(x) {
    return [
      x._new && APP.mode !== 'result' ? '<span class="tag new">NEW</span>' : '',
      ...(x.cats || []).map((c) => `<span class="tag cat">${esc(c)}</span>`),
      x._compe ? '<span class="tag cat">공모</span>' : '',
      x.cancelled ? '<span class="tag warn">취소</span>' : '',
      x._local ? `<span class="tag local">${esc(x.region)} 제한</span>` : '<span class="tag">전국</span>',
      (x.ord && x.ord !== '000') || /변경|정정/.test(x.kind || '') ? '<span class="tag warn">정정공고</span>' : '',
      x.changed && x.changed >= state.runDate ? '<span class="tag warn">일정 변경됨</span>' : '',
      ...(x.flags || []).map((f) => `<span class="tag warn">${esc(f)}</span>`),
    ].join('');
  }
  function bidBlock(x) {
    const b = x.bid || {};
    if (x._closed || APP.mode !== 'bid') return '';
    if (b.amount) {
      const basis = `사정률 ${b.rate.toFixed(2)}% × 하한율 ${b.lwlt}%${b.lwltDefault ? '(기본값)' : ''} · `
        + (b.same >= 12 ? `같은 기관 ${b.same}건 기준` : `용역 ${b.n}건 기준`);
      return `<div class="bid"><div class="bid-top"><span>추천 투찰금액 · 탭하면 복사</span></div>
        <button class="amt" data-amt="${b.amount}">${b.amount.toLocaleString('ko-KR')}<small>원</small></button>
        <p>${esc(basis)}</p></div>`;
    }
    return b.none ? `<div class="bid none"><span>추천 투찰금액</span><p>${esc(b.none)}</p></div>` : '';
  }
  function checkLine(x) {
    if (APP.mode === 'result') return '';
    const c = (x.checks || []).map((t) => `<span class="ok">✓ ${esc(t)}</span>`).join('');
    const ev = x.evidence ? `<span class="ev">“${esc(x.evidence)}”${x.doc ? ` — ${esc(x.doc)}` : ''}</span>` : '';
    const lic = x.license ? `<span class="ev">면허: ${esc(x.license)}</span>` : '';
    return (c || ev || lic) ? `<div class="checks">${c}${lic}${ev}</div>` : '';
  }
  function scheduleBlock(x) {
    const s = x.schedule || {};
    let reg;
    if (x._reg) reg = `<div class="key"><dt>참가등록 마감 <span class="ok-src">나라장터</span></dt><dd>${dateCell(x._reg)}</dd></div>`;
    else if (x._regDoc) reg = `<div class="key"><dt>참가등록 마감 <span class="src">공고문 추정</span></dt><dd>${dateCell(x._regDoc)}</dd></div>`;
    else reg = `<div class="key"><dt>참가등록 마감</dt><dd><span class="miss">원문 확인 필요</span></dd></div>`;
    const extra = [['작품제출', x._sub, '공고문'], ['개찰', x._open, '나라장터'], ['질의', parse(s['질의']), '공고문'], ['당선 발표', parse(s['발표']), '공고문']]
      .filter(([, d]) => d)
      .map(([k, d, src]) => `<div><dt>${k}${src === '공고문' ? ' <span class="src">공고문</span>' : ''}</dt><dd>${dateCell(d)}</dd></div>`).join('');
    const warn = !x._reg
      ? '<p class="warnline">⚠ 나라장터에 참가등록 마감일 정보가 없습니다. 반드시 공고 원문(설계공모 기본정보)에서 확인하세요.</p>'
      : (extra.includes('class="src"') ? '<p class="note">‘공고문’ 표시 날짜는 첨부 공고문에서 자동으로 읽은 값이라 틀릴 수 있습니다.</p>' : '');
    return `<dl class="meta sched">${reg}${extra}</dl>${warn}`;
  }

  function deadlineBlock(x) {
    // 일반 입찰: 참가자격등록 마감 + 입찰서 마감 (둘 다 나라장터 원본)
    const warn = !x._close
      ? `<p class="warnline">⚠ 나라장터에 입찰(제안서) 마감일 정보가 없습니다${/협상/.test(x.award || '') ? ' (협상에 의한 계약)' : ''}. 반드시 공고 원문에서 제출 마감일을 확인하세요.</p>` : '';
    return warn + `<dl class="meta dl2">
      <div class="key"><dt>참가자격 등록마감</dt><dd>${dateCell(x._qual)}</dd></div>
      <div class="key"><dt>입찰서 제출마감</dt><dd>${dateCell(x._close)}</dd></div>
      <div><dt>${x.price ? '추정가격' : '배정예산'}</dt><dd>${money(x._amount)}</dd></div>
      <div><dt>계약방법</dt><dd>${esc(x.method || '-')}</dd></div></dl>`;
  }

  function resultBlock(x) {
    const r = x.result; if (!r) return '';
    const mine = x.bid?.amount;
    const diff = mine && r.amount ? mine - r.amount : null;
    return `<div class="res">
      <div class="res-row"><span>1순위</span><b>${esc(r.winner || '-')}</b></div>
      <div class="res-row"><span>낙찰(1순위) 금액</span><b>${won(r.amount)}</b></div>
      <div class="res-row"><span>투찰률</span><b>${r.rate ? r.rate + '%' : '-'}</b></div>
      <div class="res-row"><span>예정가격 · 사정률</span><b>${won(r.plnprc)}${r.sajeong ? ` · ${r.sajeong.toFixed(3)}%` : ''}</b></div>
      <div class="res-row"><span>우리 추천가</span><b>${mine ? won(mine) : '-'}${diff !== null ? ` <small>(${diff > 0 ? '+' : ''}${diff.toLocaleString('ko-KR')})</small>` : ''}</b></div>
      ${r.verdict ? `<p class="verdict">${esc(r.verdict)}</p>` : ''}
      <p class="note">참가 ${r.bidders || '-'}개사${r.note ? ' · ' + esc(r.note) : ''}</p>
    </div>`;
  }

  function card(x) {
    const d = x._d;
    let dt = '-', dc = '';
    if (x.cancelled) dt = '취소';
    else if (x._closed) dt = '마감';
    else if (d !== null) { dt = dtxt(d); dc = dcls(d); }
    const org = [x.org, x.demand && x.demand !== x.org ? x.demand : ''].filter(Boolean).join(' · ');
    const url = x.url || 'https://www.g2b.go.kr/';
    const starred = state.stars.has(x.no);
    const meta = APP.mode === 'result' ? `<dl class="meta">
        <div><dt>개찰</dt><dd>${fmt(x._open || x._close)}</dd></div>
        <div><dt>${x.price ? '추정가격' : '배정예산'}</dt><dd>${money(x._amount)}</dd></div>
        <div><dt>계약방법</dt><dd>${esc(x.method || '-')}</dd></div></dl>`
      : x._compe ? scheduleBlock(x) : deadlineBlock(x);
    const dim = APP.mode === 'result' ? false : x._closed;
    return `<article class="card ${dim ? 'closed' : ''} ${x.cancelled ? 'cancel' : ''}">
      <div class="tags">${tags(x)}</div>
      <h2 class="title">${esc(x.title)}</h2>
      <p class="org">${esc(org)}</p>
      ${meta}${bidBlock(x)}${APP.mode === 'result' ? resultBlock(x) : ''}${checkLine(x)}
      <div class="actions">
        <a class="primary" href="${esc(url)}" target="_blank" rel="noopener">${APP.mode === 'bid' && !x._closed && !x._compe ? '원문·투찰 ↗' : '공고 원문 ↗'}</a>
        <button class="copy" data-no="${esc(x.no)}">번호 복사</button>
        <button class="star ${starred ? 'on' : ''}" data-no="${esc(x.no)}">${starred ? '★ 관심' : '☆ 관심'}</button>
      </div></article>`;
  }

  function render() {
    renderSummary(); renderChips();
    const arr = visible();
    const empty = { bid: '아직 수집된 공고가 없습니다.<br>설정 후 다음 날 아침부터 채워집니다.', compe: '진행 중인 설계공모가 없습니다.', result: '아직 개찰결과가 붙은 공고가 없습니다.<br>모아둔 공고의 개찰이 끝나면 다음 날 아침에 나타납니다.' }[APP.mode];
    $('#list').innerHTML = arr.length ? arr.map(card).join('') : `<p class="empty">${base().length ? '조건에 맞는 공고가 없습니다.' : empty}</p>`;
  }

  // ---------------------------------------------------------------- 이벤트
  $('#q').addEventListener('input', (e) => { state.q = e.target.value; render(); });
  $('#cats').addEventListener('click', (e) => { const b = e.target.closest('.chip'); if (b) { state.cat = b.dataset.v; render(); } });
  $('#region')?.addEventListener('click', (e) => {
    const b = e.target.closest('button'); if (!b) return;
    state.region = b.dataset.v;
    document.querySelectorAll('#region button').forEach((x) => x.classList.toggle('on', x === b));
    render();
  });
  const sortEl = $('#sort');
  if (sortEl) {
    if (![...sortEl.options].some((o) => o.value === state.sort)) state.sort = sortEl.options[0].value;
    sortEl.value = state.sort;
    sortEl.addEventListener('change', (e) => { state.sort = e.target.value; store.set('sort-' + APP.mode, state.sort); render(); });
  }
  const sc = $('#showClosed');
  if (sc) { sc.checked = state.showClosed; sc.addEventListener('change', (e) => { state.showClosed = e.target.checked; render(); }); }
  $('#summary').addEventListener('click', (e) => {
    const b = e.target.closest('.stat'); if (!b) return;
    const go = b.dataset.go;
    if (go === 'soon') { state.cat = 'all'; state.sort = 'close'; if (sortEl) sortEl.value = 'close'; } else state.cat = go;
    render(); window.scrollTo({ top: $('.controls').offsetTop, behavior: 'smooth' });
  });
  $('#list').addEventListener('click', (e) => {
    const s = e.target.closest('.star');
    if (s) { const no = s.dataset.no; state.stars.has(no) ? state.stars.delete(no) : state.stars.add(no); store.set('stars', [...state.stars]); render(); return; }
    const a = e.target.closest('.amt');
    if (a) { copy(a.dataset.amt, `${(+a.dataset.amt).toLocaleString('ko-KR')}원`); return; }
    const c = e.target.closest('.copy');
    if (c) copy(c.dataset.no, `공고번호 ${c.dataset.no}`);
  });

  fetch(APP.base + 'data/bids.json?t=' + Date.now(), { cache: 'no-store' })
    .then((r) => r.json())
    .then((d) => {
      state.runDate = d.runDate || '';
      state.items = (d.items || []).map(enrich);
      $('#updated').textContent = d.updated ? `업데이트 ${d.updated}` : '아직 수집 전';
      render();
    })
    .catch(() => { $('#updated').textContent = '데이터를 불러오지 못했습니다'; render(); });

  if ('serviceWorker' in navigator) {
    window.addEventListener('load', () => navigator.serviceWorker.register(APP.base + 'sw.js', { scope: APP.base || './' }).catch(() => {}));
  }
})();
