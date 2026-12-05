(() => {
  const $ = (s) => document.querySelector(s);
  const store = {
    get(k, d) { try { return JSON.parse(localStorage.getItem(k)) ?? d; } catch { return d; } },
    set(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch {} },
  };
  const state = {
    items: [], runDate: '', cat: 'all', region: 'all', q: '',
    sort: store.get('sort', 'close'), showClosed: false, stars: new Set(store.get('stars', [])),
  };
  const today = new Date();
  today.setHours(0, 0, 0, 0);

  const parse = (s) => {
    if (!s) return null;
    const m = String(s).match(/(\d{4})-?(\d{2})-?(\d{2})(?:[ T]?(\d{2}):?(\d{2}))?/);
    return m ? new Date(+m[1], m[2] - 1, +m[3], +(m[4] || 0), +(m[5] || 0)) : null;
  };
  const dday = (d) => {
    if (!d) return null;
    const x = new Date(d); x.setHours(0, 0, 0, 0);
    return Math.round((x - today) / 864e5);
  };
  const money = (n) => {
    if (!n) return '-';
    if (n >= 1e8) return (n / 1e8).toFixed(n >= 1e9 ? 1 : 2).replace(/\.?0+$/, '') + '억';
    return Math.round(n / 1e4).toLocaleString('ko-KR') + '만';
  };
  const fmt = (d) => d ? `${d.getMonth() + 1}/${d.getDate()} ${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}` : '-';
  const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

  function toast(msg) {
    let t = $('.toast');
    if (!t) { t = document.createElement('div'); t.className = 'toast'; document.body.appendChild(t); }
    t.textContent = msg; t.classList.add('show');
    clearTimeout(t._h); t._h = setTimeout(() => t.classList.remove('show'), 1600);
  }

  function enrich(x) {
    x._close = parse(x.close);
    x._posted = parse(x.posted);
    x._d = dday(x._close);
    x._closed = x.cancelled || (x._close ? x._close < new Date() : false);
    x._new = x.firstSeen === state.runDate;
    x._local = x.region && x.region !== '전국';
    x._amount = x.price || x.budget || 0;
    return x;
  }

  function visible() {
    const q = state.q.trim().toLowerCase();
    let arr = state.items.filter((x) => {
      if (!state.showClosed && x._closed) return false;
      if (state.cat === 'new' && !x._new) return false;
      if (state.cat === 'star' && !state.stars.has(x.no)) return false;
      if (!['all', 'new', 'star'].includes(state.cat) && !(x.cats || []).includes(state.cat)) return false;
      if (state.region === '전국' && x._local) return false;
      if (state.region === 'local' && !x._local) return false;
      if (q && !`${x.title} ${x.org} ${x.demand} ${x.no}`.toLowerCase().includes(q)) return false;
      return true;
    });
    const far = 1e15;
    if (state.sort === 'close') arr.sort((a, b) => (a._closed - b._closed) || ((a._close?.getTime() ?? far) - (b._close?.getTime() ?? far)));
    if (state.sort === 'posted') arr.sort((a, b) => (b._posted?.getTime() ?? 0) - (a._posted?.getTime() ?? 0));
    if (state.sort === 'price') arr.sort((a, b) => b._amount - a._amount);
    return arr;
  }

  function renderSummary() {
    const open = state.items.filter((x) => !x._closed);
    const fresh = state.items.filter((x) => x._new && !x._closed);
    const soon = open.filter((x) => x._d !== null && x._d <= 2);
    $('#summary').innerHTML = `
      <button class="stat hot" data-go="new"><b>${fresh.length}</b><span>오늘 새 공고</span></button>
      <button class="stat" data-go="all"><b>${open.length}</b><span>진행 중</span></button>
      <button class="stat warn" data-go="soon"><b>${soon.length}</b><span>마감 2일 이내</span></button>`;
  }

  function renderChips() {
    const counts = {};
    const open = state.items.filter((x) => state.showClosed || !x._closed);
    open.forEach((x) => (x.cats || []).forEach((c) => (counts[c] = (counts[c] || 0) + 1)));
    const order = ['설계', '감리', '연구', '기타'];
    const cats = Object.keys(counts).sort((a, b) => ((order.indexOf(a) + 1 || 99) - (order.indexOf(b) + 1 || 99)));
    const chips = [['all', '전체', open.length], ['new', '새 공고', open.filter((x) => x._new).length],
      ...cats.map((c) => [c, c, counts[c]]), ['star', '★ 관심', open.filter((x) => state.stars.has(x.no)).length]];
    $('#cats').innerHTML = chips.map(([v, l, n]) =>
      `<button class="chip ${state.cat === v ? 'on' : ''}" data-v="${esc(v)}">${esc(l)}<small>${n}</small></button>`).join('');
  }

  function card(x) {
    const d = x._d;
    let dtxt = '-', dcls = '';
    if (x.cancelled) dtxt = '취소';
    else if (x._closed) dtxt = '마감';
    else if (d !== null) { dtxt = d === 0 ? 'D-day' : `D-${d}`; dcls = d <= 2 ? 'urgent' : d <= 5 ? 'soon' : ''; }
    const tags = [
      x._new ? '<span class="tag new">NEW</span>' : '',
      ...(x.cats || []).map((c) => `<span class="tag cat">${esc(c)}</span>`),
      x._local ? `<span class="tag local">${esc(x.region)} 제한</span>` : '<span class="tag">전국</span>',
      x.changed || (x.ord && x.ord !== '000') ? '<span class="tag warn">정정</span>' : '',
      ...(x.flags || []).map((f) => `<span class="tag warn">${esc(f)}</span>`),
    ].join('');
    const org = [x.org, x.demand && x.demand !== x.org ? x.demand : ''].filter(Boolean).join(' · ');
    const amountLabel = x.price ? '추정가격' : '배정예산';
    const url = x.url || 'https://www.g2b.go.kr/';
    const starred = state.stars.has(x.no);
    return `<article class="card ${x._closed ? 'closed' : ''} ${x.cancelled ? 'cancel' : ''}">
      <div class="tags">${tags}</div>
      <h2 class="title">${esc(x.title)}</h2>
      <p class="org">${esc(org)}</p>
      <dl class="meta">
        <div><dt>마감</dt><dd><span class="dday ${dcls}">${dtxt}</span> ${fmt(x._close)}</dd></div>
        <div><dt>${amountLabel}</dt><dd>${money(x._amount)}</dd></div>
        <div><dt>계약방법</dt><dd>${esc(x.method || '-')}</dd></div>
      </dl>
      ${bidBlock(x)}
      ${checkLine(x)}
      <div class="actions">
        <a class="primary" href="${esc(url)}" target="_blank" rel="noopener">공고 원문 ↗</a>
        <button class="copy" data-no="${esc(x.no)}">번호 복사</button>
        <button class="star ${starred ? 'on' : ''}" data-no="${esc(x.no)}">${starred ? '★ 관심' : '☆ 관심'}</button>
      </div>
    </article>`;
  }

  function bidBlock(x) {
    const b = x.bid || {};
    if (x._closed) return '';
    if (b.amount) {
      const basis = `사정률 ${b.rate.toFixed(2)}% × 하한율 ${b.lwlt}%${b.lwltDefault ? '(기본값)' : ''} · `
        + (b.same >= 12 ? `같은 기관 ${b.same}건 기준` : `용역 ${b.n}건 기준`);
      return `<div class="bid">
        <div class="bid-top"><span>추천 투찰금액</span><button class="copy-amt" data-amt="${b.amount}">복사</button></div>
        <strong>${b.amount.toLocaleString('ko-KR')}<small>원</small></strong>
        <p>${esc(basis)}</p></div>`;
    }
    return b.none ? `<div class="bid none"><span>추천 투찰금액</span><p>${esc(b.none)}</p></div>` : '';
  }

  function checkLine(x) {
    const c = (x.checks || []).map((t) => `<span class="ok">✓ ${esc(t)}</span>`).join('');
    const ev = x.evidence ? `<span class="ev">“${esc(x.evidence)}”${x.doc ? ` — ${esc(x.doc)}` : ''}</span>` : '';
    const lic = x.license ? `<span class="ev">면허: ${esc(x.license)}</span>` : '';
    return (c || ev || lic) ? `<div class="checks">${c}${lic}${ev}</div>` : '';
  }

  function render() {
    renderSummary();
    renderChips();
    const arr = visible();
    $('#list').innerHTML = arr.length ? arr.map(card).join('')
      : `<p class="empty">${state.items.length ? '조건에 맞는 공고가 없습니다.' : '아직 수집된 공고가 없습니다.<br>첫 수집은 설정 후 다음 날 아침에 이뤄집니다.'}</p>`;
  }

  // 이벤트
  $('#q').addEventListener('input', (e) => { state.q = e.target.value; render(); });
  $('#cats').addEventListener('click', (e) => {
    const b = e.target.closest('.chip'); if (!b) return;
    state.cat = b.dataset.v; render();
  });
  $('#region').addEventListener('click', (e) => {
    const b = e.target.closest('button'); if (!b) return;
    state.region = b.dataset.v;
    document.querySelectorAll('#region button').forEach((x) => x.classList.toggle('on', x === b));
    render();
  });
  $('#sort').value = state.sort;
  $('#sort').addEventListener('change', (e) => { state.sort = e.target.value; store.set('sort', state.sort); render(); });
  $('#showClosed').addEventListener('change', (e) => { state.showClosed = e.target.checked; render(); });
  $('#summary').addEventListener('click', (e) => {
    const b = e.target.closest('.stat'); if (!b) return;
    const go = b.dataset.go;
    if (go === 'soon') { state.cat = 'all'; state.sort = 'close'; $('#sort').value = 'close'; }
    else state.cat = go;
    render();
    window.scrollTo({ top: $('.controls').offsetTop, behavior: 'smooth' });
  });
  $('#list').addEventListener('click', async (e) => {
    const s = e.target.closest('.star');
    if (s) {
      const no = s.dataset.no;
      state.stars.has(no) ? state.stars.delete(no) : state.stars.add(no);
      store.set('stars', [...state.stars]);
      render();
      return;
    }
    const a = e.target.closest('.copy-amt');
    if (a) {
      try { await navigator.clipboard.writeText(a.dataset.amt); toast(`${(+a.dataset.amt).toLocaleString('ko-KR')}원 복사됨`); }
      catch { toast(a.dataset.amt); }
      return;
    }
    const c = e.target.closest('.copy');
    if (c) {
      try { await navigator.clipboard.writeText(c.dataset.no); toast(`공고번호 ${c.dataset.no} 복사됨`); }
      catch { toast(c.dataset.no); }
    }
  });

  // 데이터 불러오기
  fetch('data/bids.json?t=' + Date.now(), { cache: 'no-store' })
    .then((r) => r.json())
    .then((d) => {
      state.runDate = d.runDate || '';
      state.items = (d.items || []).map(enrich);
      $('#updated').textContent = d.updated ? `업데이트 ${d.updated}` : '아직 수집 전';
      render();
    })
    .catch(() => { $('#updated').textContent = '데이터를 불러오지 못했습니다'; render(); });

  if ('serviceWorker' in navigator) {
    window.addEventListener('load', () => navigator.serviceWorker.register('sw.js').catch(() => {}));
  }
})();
