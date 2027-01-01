// 모든 화면이 함께 쓰는 것: 값마다 다른 길이와 자리, 모르는 말 풀이, 옆에서 열리는 창, 메뉴.
const ui = (() => {
  const $ = (s, e = document) => e.querySelector(s), $$ = (s, e = document) => [...e.querySelectorAll(s)];
  const num = (text) => parseFloat(String(text).replace(/[,+]/g, ''));                  // "+3.4%p", "1,250억"
  const tone = (v) => v > 0 ? 'up' : v < 0 ? 'down' : '';
  const esc = (s) => String(s).replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);
  const sg = (text, cls = '') => `<span class="n ${tone(num(text))} ${cls}">${esc(text)}</span>`;   // 부호가 붙은 글자를 색으로
  const josa = (w, a, b) => {                                                            // 괄호 안은 읽지 않는다
    const c = w.replace(/\([^)]*\)$/, '').slice(-1), k = c.charCodeAt(0);
    return w + ((k >= 0xAC00 && k <= 0xD7A3 ? (k - 0xAC00) % 28 : /[013678LMNRlmnr]/.test(c)) ? a : b);
  };
  const term = (w, k) => `<button type="button" class="term" data-term="${k}">${w}</button>`;
  const tag = (v, c = '') => `<span class="tag ${v} ${c}">${{ pass: '통과', hold: '보류', reject: '기각' }[v]}</span>`;
  const press = (b) => $$('button', b.parentNode).forEach((x) => x.setAttribute('aria-pressed', x === b));
  const paint = (root = document) => $$('[data-s]', root).forEach((e) => { e.style.cssText = e.dataset.s; });
  const fill = (el, html) => { el.innerHTML = html; paint(el); };
  /* 가운데에서 왼쪽이나 오른쪽으로 뻗는 막대 */
  const axis = (v, max) => `<span class="ax"><i class="${v < 0 ? 'd' : 'u'}" data-s="${v < 0 ? 'right' : 'left'}:50%;width:${max ? Math.abs(v) / max * 50 : 0}%"></i></span>`;

  const TERMS = {
    kospi: ['코스피', '우리나라 큰 회사들이 모인 주식시장이에요. 이 시장에 있는 회사들의 주가를 하나로 묶은 숫자도 코스피라고 불러요.'],
    kosdaq: ['코스닥', '중소기업과 기술 기업이 많이 모인 주식시장이에요.'],
    kospi200: ['코스피 200', '코스피에서 규모가 크고 거래가 많은 200개 회사를 묶은 숫자예요.'],
    avg200: ['200일 평균', '최근 200거래일 동안의 코스피를 평균 낸 값이에요. 지금 코스피가 이 값보다 낮으면 하락세로 봐요. 200거래일은 약 열 달이에요.'],
    vol: ['변동성', '가격이 얼마나 크게 오르내리는지 나타내는 숫자예요. 클수록 하루하루 가격 차이가 커요.'],
    mood: ['공포·탐욕 지수', '투자자들이 겁을 먹었는지, 들떠 있는지를 0점에서 100점으로 나타내요. 0에 가까우면 공포, 100에 가까우면 탐욕이에요.'],
    inst: ['기관', '은행, 보험사, 연기금처럼 큰돈을 운용하는 회사들이에요.'],
    pp: ['%p', '퍼센트끼리 뺀 값이에요. 수익률이 12%와 5%라면 차이는 7%p예요.'],
    bench: ['후보 300종목 평균', '코스피와 코스닥에서 규모가 큰 300종목을 모두 같은 금액으로 샀을 때의 결과예요. 전략이 이보다 나아야 고른 의미가 있어요.'],
    avg: ['평균', '전략이 고를 수 있는 종목을 모두 같은 금액으로 샀을 때의 결과예요. 전략이 이보다 나아야 고른 의미가 있어요.'],
    pass: ['통과', '검사 8가지를 모두 넘은 상태예요. 통과한 전략만 모의 포트폴리오에 들어가요. 앞으로도 잘된다는 뜻은 아니에요.'],
    hold: ['보류', '통과도 기각도 아닌 상태예요. 아직 판단하기에 부족한 점이 있어서, 분기마다 새 기록을 더해 다시 검사해요.'],
    reject: ['기각', '꼭 넘어야 하는 검사에서 떨어진 상태예요. 새 기록이 쌓이면 분기마다 다시 검사해요.'],
    stress: ['금융 스트레스 지수', '미국 금융시장이 얼마나 불안한지 나타내는 숫자예요. 미국 금융조사국이 33개 지표로 계산해요. 0이 평소 수준이고, 0보다 낮으면 평소보다 안정적이에요.'],
    vix: ['VIX', '미국 주가가 앞으로 30일 동안 얼마나 크게 움직일지 시장이 예상한 값이에요. 불안할수록 높아져요.'],
    etf: ['ETF', '여러 주식을 한 바구니에 담아 주식처럼 사고팔 수 있게 만든 상품이에요.'],
    cap: ['시가총액', '회사 전체의 값이에요. 주가에 주식 수를 곱해서 구해요.'],
    x2: ['2배로 움직이는 ETF', '지수가 하루에 1% 오르면 2% 오르고, 1% 내리면 2% 내려요. 오래 갖고 있으면 지수의 2배와 달라져요. 오르내림이 반복되면 지수가 제자리여도 손해를 볼 수 있어요.'],
    xi: ['거꾸로 움직이는 ETF', '지수가 하루에 1% 내리면 1% 오르고, 1% 오르면 1% 내려요. 오래 갖고 있으면 지수와 정확히 반대로 움직이지 않아요.'],
    xi2: ['거꾸로 2배 움직이는 ETF', '지수가 하루에 1% 내리면 2% 오르고, 1% 오르면 2% 내려요. 오르내림이 반복되면 지수가 제자리여도 손해를 볼 수 있어요.'],
    cc: ['커버드콜 ETF', '주식을 담은 채로 옵션을 팔아서 받은 돈을 분배금으로 나눠 줘요. 그 대신 주가가 크게 올라도 일정 수준까지만 따라 올라요.'],
  };

  /* 창. 내용은 글자이거나 화면에 숨겨 둔 template이다 */
  const dlg = $('#dlg'), drawers = [];
  function open(title, sub, body, small) {
    dlg.className = small ? 'small' : '';
    const box = $('#dbody');
    box.innerHTML = `<h2 id="dt">${esc(title)}</h2>${sub ? `<p class="sub">${esc(sub)}</p>` : ''}`;
    if (typeof body === 'string') box.insertAdjacentHTML('beforeend', body); else box.append(body);
    paint(box);
    if (!dlg.open) dlg.showModal();
    dlg.scrollTop = 0;
    drawers.forEach((draw) => draw(box));
  }
  function sheet(id) {
    const t = document.getElementById(id);
    open(t.dataset.title, t.dataset.sub, t.content.cloneNode(true), 'small' in t.dataset);
  }

  /* 작성 중인 전략. 이 브라우저에만 두고 회원과 화면마다 따로 둔다. 맡기거나 로그아웃하면 지우고, 30일이 지나도 지운다 */
  const draft = (() => {
    const HEAD = 'arbiter-draft:', SENT = 'arbiter-sent', { me, returned } = $('main').dataset, path = location.pathname;
    const here = me && `${HEAD}${me}:${path === '/' || path === '/strategies' ? '/new' : path + location.search}`;
    const quiet = (f) => { try { return f(); } catch { return null; } };                 // 저장이 막힌 브라우저에서도 전략은 맡길 수 있다
    const read = (k) => quiet(() => JSON.parse(localStorage.getItem(k)));
    const drop = (k = here) => quiet(() => localStorage.removeItem(k));
    const all = () => quiet(() => Object.keys(localStorage).filter((k) => k.startsWith(HEAD))) || [];
    const old = (d) => !(Date.now() - d?.at < 30 * 864e5);
    all().forEach((k) => { if (old(read(k)) || me && !k.startsWith(`${HEAD}${me}:`)) drop(k); });
    const sent = quiet(() => sessionStorage.getItem(SENT));
    if (sent) {                                                                          // 방금 낸 것이 받아들여졌으면 지우고, 되돌아왔으면 이 화면의 것으로 옮긴다
      const was = read(sent), back = returned !== undefined;
      if (back || /^\/(drafts|verifications)\//.test(path)) drop(sent);
      if (back && here && was) quiet(() => localStorage.setItem(here, JSON.stringify(was)));
      quiet(() => sessionStorage.removeItem(SENT));
    }
    $('#logout')?.addEventListener('submit', () => all().forEach(drop));
    return {
      returned: returned !== undefined,
      get: () => here && read(here) || {},
      put(part) {
        if (!here) return;
        const d = { ...read(here), ...part, at: Date.now() };
        if (d.text == null && !d.wz) drop(); else quiet(() => localStorage.setItem(here, JSON.stringify(d)));
      },
      drop: () => drop(),
      sent: () => here && quiet(() => sessionStorage.setItem(SENT, here)),
    };
  })();

  const menus = $$('.icons details');
  document.addEventListener('click', (e) => {
    menus.forEach((m) => { if (!m.contains(e.target)) m.open = false; });
    const b = e.target.closest('button');
    if (e.target === dlg || b?.classList.contains('x')) dlg.close();
    else if (b?.dataset.term) open(TERMS[b.dataset.term][0], '', `<p class="gap-s">${TERMS[b.dataset.term][1]}</p>`, true);
    else if (b?.dataset.sheet) sheet(`s-${b.dataset.sheet}`);
  });
  document.addEventListener('keydown', (e) => { if (e.key === 'Escape') menus.forEach((m) => { m.open = false; }); });
  paint();

  return { $, $$, num, tone, esc, sg, josa, term, tag, press, paint, fill, axis, open, drawers, draft };
})();
