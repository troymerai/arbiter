// 시장 화면의 업종 지도, 분야별 ETF, ETF 순위. 넓이는 시가총액, 색은 등락률이다.
(() => {
  const root = document.getElementById('market');
  if (!root) return;
  const { $, $$, num, tone, esc, sg, josa, term, press, fill, axis, open } = ui;
  const data = JSON.parse(root.dataset.market);
  const PER = ['', '1일', '1주', '1개월', '6개월'], LIM = [0, [.25, 1, 2, 3], [.5, 1.5, 3, 5], [1, 4, 8, 12], [2, 10, 20, 30]];   // 색이 짙어지는 등락률(%)
  const worth = (text) => num(text) * (text.endsWith('조') ? 1e4 : 1);                     // 억 원
  const easy = (name) => data.names[name] || [name, ''];
  const shade = (v, i) => { const n = LIM[i].filter((x) => Math.abs(v) >= x).length; return n ? (v > 0 ? 'u' : 'd') + n : 'z'; };
  let market = 0, per = 1;
  const rows = () => data.markets[market].rows;
  const heat = () => data.heat?.[market]?.sectors;

  /* ---- 네모 나누기 ---- */
  function squares(list, x, y, w, h) {                               // 큰 것부터 넣으며 네모가 길쭉해지지 않게 줄을 바꾼다
    const k = w * h / list.reduce((s, v) => s + v, 0), out = [];
    for (let i = 0; i < list.length;) {
      const side = Math.min(w, h);
      let row = [], sum = 0, bad = Infinity;
      while (i < list.length) {
        const a = list[i] * k, n = (sum + a) / side, worst = Math.max(...[...row, a].map((v) => Math.max(n * n / v, v / n / n)));
        if (row.length && worst > bad) break;
        row.push(a); sum += a; bad = worst; i++;
      }
      const d = sum / side;
      let at = 0;
      for (const a of row) { const l = a / d; out.push(w < h ? [x + at, y, l, d] : [x, y + at, d, l]); at += l; }
      if (w < h) { y += d; h -= d; } else { x += d; w -= d; }
    }
    return out;
  }
  const GAP = 2;
  const box = ([x, y, w, h]) => `left:${(x + GAP).toFixed(1)}px;top:${(y + GAP).toFixed(1)}px;width:${(w - 2 * GAP).toFixed(1)}px;height:${(h - 2 * GAP).toFixed(1)}px`;
  const wide = (s) => [...s].reduce((n, c) => n + (c > '가' ? .92 : c === ' ' ? .28 : c === '·' ? .4 : .64), 0);   // 글자 크기 1일 때의 너비
  function fit(name, move, w, h, max) {                              // 네모에 들어가는 가장 큰 글자. 이름은 두 줄까지
    const parts = name.split(/(?<=[· ])/), half = parts.length > 1 ? Math.max(...parts.map(wide)) : wide(name) / 2 + .95;
    for (let f = max; f >= 13; f--) {
      const p = f > 20 ? 16 : f > 15 ? 11 : 8, iw = w - 2 * GAP - 2 * p, ih = h - 2 * GAP - 2 * p, one = wide(name) * f <= iw;
      if ((one || half * f <= iw) && wide(move) * f * .95 <= iw && ((one ? 1 : 2) + 1) * f * 1.25 <= ih) return [f, p];
    }
    return null;
  }
  function pack(list, area, x, y, w, h, max, hidden) {               // 글자가 들어가지 않는 작은 네모는 '그 외'로 합친다
    for (let n = list.length; n > 0; n--) {
      const a = list.slice(0, n), whole = n === list.length && !hidden;
      const z = { a: Math.max(area - a.reduce((s, v) => s + v.a, 0), area * .012) }, k = a.findIndex((s) => s.a < z.a);
      for (const at of whole ? [-1] : k < 0 ? [n] : [n, k]) {
        const l = [...a];
        if (!whole) l.splice(at, 0, z);
        const r = squares(l.map((s) => s.a), x, y, w, h), rest = whole ? null : r.splice(at, 1)[0];
        const f = a.map((s, i) => fit(s.t, s.p, r[i][2], r[i][3], max));
        if (f.every(Boolean) && (whole || (rest[2] >= 44 && rest[3] >= 44))) return { a, r, f, rest };
      }
    }
    return null;
  }

  /* ---- 업종 지도 ---- */
  function map(el) {
    const W = el.clientWidth, sectors = heat();
    if (!W || !sectors) return true;
    const small = W < 600, H = Math.round(small ? W * 1.75 : Math.max(520, W * .34)), moves = Object.fromEntries(rows().map((x) => [x[0], x[per]]));
    const size = (list) => list.reduce((s, c) => s + worth(c[1]), 0), total = rows().length;
    const list = Object.entries(sectors).filter(([name]) => name in moves).map(([name, cs]) =>
      ({ a: size(cs), t: easy(name)[0], p: moves[name], name, cs: [...cs].sort((a, b) => worth(b[1]) - worth(a[1])) })).sort((a, b) => b.a - a.a);
    const all = Object.values(sectors).reduce((s, cs) => s + size(cs), 0), m = pack(list, all, 0, 0, W, H, small ? 18 : 24, list.length < total);
    if (!m) return false;
    const body = (t, p) => `<b>${t}</b><span class="n">${esc(p)}</span>`, split = (s) => esc(s).replace(/·/g, '&#8288;·<wbr>');
    const other = (r, n) => `data-s="${box(r)}"><span class="ot">그 외 ${n}개</span>`;
    el.style.height = `${H}px`;
    fill(el, m.a.map((o, i) => {
      const r = m.r[i], [w, h] = r.slice(2), f = m.f[i];
      const q = o.a / all > .06 && w > 190 && h > 150
        && pack(o.cs.map((c) => ({ a: worth(c[1]), t: c[0], p: c[per + 1] })), o.a, 0, 0, w - 2 * GAP - 8, h - 2 * GAP - 44, small ? 19 : 30, false);
      if (q) {
        const inside = q.a.map((c, j) => `<span class="tl ${shade(num(c.p), per)}" data-n="${esc(c.t)}" data-p="${esc(c.p)}" data-s="${box(q.r[j])};font-size:${q.f[j][0]}px;padding:${q.f[j][1]}px">${body(esc(c.t), c.p)}</span>`);
        if (q.rest) inside.push(`<span class="tl z" ${other(q.rest, o.cs.length - q.a.length)}</span>`);
        return `<button class="sec-box" data-sec="${esc(o.name)}" data-s="${box(r)}"><span class="hd"><b>${esc(o.t)}</b><span class="n ${tone(num(o.p))}">${esc(o.p)}</span></span><span class="in-box">${inside.join('')}</span></button>`;
      }
      const big = w > 260 && h > 150 ? `<small>${esc(o.cs.slice(0, w > 500 ? 4 : 2).map((c) => c[0]).join(', '))}</small>` : '';
      return `<button class="tl ${shade(num(o.p), per)}" data-sec="${esc(o.name)}" data-n="${esc(o.t)}" data-p="${esc(o.p)}" data-s="${box(r)};font-size:${f[0]}px;padding:${f[1]}px">${body(split(o.t), o.p)}${big}</button>`;
    }).join('') + (m.rest ? `<button class="tl z" data-rest ${other(m.rest, total - m.a.length)}</button>` : '') + '<div class="tip" hidden></div>');
    const tip = $('.tip', el);
    el.onpointermove = (e) => {
      const q = e.pointerType === 'mouse' && e.target.closest('[data-n]');
      tip.hidden = !q;
      if (!q) return;
      tip.innerHTML = `${esc(q.dataset.n)} <b>${esc(q.dataset.p)}</b>`;
      const r = el.getBoundingClientRect(), x = e.clientX - r.left, y = e.clientY - r.top;
      tip.style.transform = `translate(${Math.max(0, Math.min(W - tip.offsetWidth, x + 14))}px,${y > 50 ? y - 46 : y + 18}px)`;
    };
    el.onpointerleave = () => { tip.hidden = true; };
    return true;
  }
  let seen = heat() ? 'map' : 'rank';
  function sectors() {
    const list = [...rows()].sort((a, b) => num(b[per]) - num(a[per])), max = Math.max(...list.map((x) => Math.abs(num(x[per])))) * 1.02;
    const up = list.filter((x) => num(x[per]) > 0).length, half = Math.ceil(list.length / 2), L = LIM[per], el = $('#hm');
    const name = data.markets[market].market === '코스피' ? '업종' : `${data.markets[market].market} 업종`;
    $('#sh').textContent = up === 0 ? `${name} ${list.length}개 중 오른 것이 없어요` : up === list.length ? `${name} ${list.length}개가 모두 올랐어요` : `${name} ${list.length}개 중 ${up}개가 올랐어요`;
    $('#vw').hidden = !heat();
    el.hidden = seen !== 'map';
    if (seen === 'map' && !map(el)) el.hidden = true;                // 너무 좁아 나눌 수 없으면 순위로 보여 준다
    const shown = !el.hidden;
    $('#sl').hidden = shown;
    $('#lg').hidden = !shown;
    $('#ss').innerHTML = `${shown ? `네모가 클수록 ${term('시가총액', 'cap')}이 큰 업종이에요.` : '많이 오른 순서예요.'} 누르면 어떤 회사가 있는지 볼 수 있어요.`;
    const cell = (x) => x ? `<button data-sec="${esc(x[0])}">${esc(easy(x[0])[0])}</button>${axis(num(x[per]), max)}${sg(x[per])}` : '';
    fill($('#sl'), innerWidth >= 768 ? list.slice(0, half).map((x, i) => `<li>${cell(x)}<span class="void"></span>${cell(list[i + half])}</li>`).join('') : list.map((x) => `<li>${cell(x)}</li>`).join(''));
    $('#lg').innerHTML = `<span>${L[3]}% 이상 내림</span>${['d4', 'd3', 'd2', 'd1', 'z', 'u1', 'u2', 'u3', 'u4'].map((c) => `<i class="${c}"></i>`).join('')}<span>${L[3]}% 이상 오름</span>`;
  }
  const won = (text) => text === '-' ? text : `${text} 원`;
  function sector(key) {
    const x = rows().find((r) => r[0] === key), [name, about] = easy(key), here = data.markets[market].market, f = data.flows?.[here]?.[key];
    const cs = [...(heat()?.[key] || [])].sort((a, b) => worth(b[1]) - worth(a[1])), many = Object.values(heat() || {}).reduce((s, v) => s + v.length, 0);
    const who = f && ['외국인', '기관', '개인'].map((w, i) => [w, worth(f[i]), f[i]]), top = who && [...who].sort((a, b) => b[1] - a[1])[0];
    const max = who && Math.max(...who.map((w) => Math.abs(w[1]))), flow = f?.[3]?.match(/^(개선|둔화) (\d+)일째/);
    open(name, about, `<p class="pct gap-h ${tone(num(x[1]))}">${esc(x[1])}</p><p class="sub">${esc(data.day)} 하루 동안의 등락이에요.</p>
      <ul class="four">${[2, 3, 4].map((i) => `<li><span>${PER[i]}</span>${sg(x[i])}</li>`).join('')}</ul>
      ${cs.length ? `<h3>규모가 큰 회사</h3><ul class="rows">${cs.slice(0, 6).map((c) => `<li><span><b>${esc(c[0])}</b><small>시가총액 ${esc(won(c[1]))}</small></span>${sg(c[2])}</li>`).join('')}</ul>` : ''}
      ${who ? `<h3>${top[1] > 0 ? `최근 1주 동안 ${josa(top[0], '이', '가')} 가장 많이 샀어요` : '최근 1주 동안 사고판 금액'}</h3><p class="sub">산 금액에서 판 금액을 뺀 값이에요.${
        flow ? ` 외국인과 기관이 사는 흐름은 ${flow[2]}일째 ${flow[1] === '개선' ? '강해지고' : '약해지고'} 있어요.` : ''}</p>
      <ul class="dv gap-t">${who.map((w) => `<li><b>${w[0]}</b>${axis(w[1], max)}${sg(won(w[2]))}</li>`).join('')}</ul>` : ''}
      <p class="sub fine gap-m">거래소에서 쓰는 업종 이름은 '${esc(key)}'${josa(key, '이에요', '예요').slice(key.length)}. 최근 6개월 수익률은 ${here} 업종 ${rows().length}개 중 ${esc(x[5])}위예요.${
        cs.length ? ` 시가총액이 큰 ${many}종목 중 ${cs.length}종목이 이 업종이에요.` : ''}</p>`);
  }

  /* ---- 분야별 대표 ETF ---- */
  function fields(i) {
    const list = data.etfs, up = list.filter((x) => num(x[i]) > 0).length, head = `분야별 대표 ETF ${list.length}개`;
    $('#fh').textContent = up === 0 ? `${head} 중 오른 것이 없어요` : up === list.length ? `${head}가 모두 올랐어요` : `${head} 중 ${up}개가 올랐어요`;
    $('#fl').innerHTML = list.map((x) => `<li class="${{ up: 'u', down: 'd' }[tone(num(x[i]))] || ''}"><b>${esc(x[1])}</b><small>${esc(x[2])}</small>${sg(x[i])}</li>`).join('');
  }

  /* ---- ETF 순위 ---- */
  const KIND = { up: '1개월 상승률', down: '1개월 하락률', vol: '거래대금' };
  let kind = 'up', who = '외국인';
  const ranked = (title) => [...data.ranks, ...(data.bought || [])].filter((x) => x.title === title);
  const care = (name) => {                                           // 조심할 점은 상품 이름에서 읽는다
    const double = /레버리지|2X/i.test(name), back = /인버스/.test(name);
    return double && back ? ['xi2', '거꾸로 2배'] : double ? ['x2', '2배'] : back ? ['xi', '거꾸로'] : /커버드콜/.test(name) ? ['cc', '커버드콜'] : null;
  };
  const line = (x, i, show) => {
    const c = care(x.text), what = data.what[x.text]?.[0];
    return `<li><i class="no">${i + 1}</i><span><b>${esc(x.text)}</b>${c ? ` <button class="chip wn" data-term="${c[0]}">${c[1]}</button>` : ''}${what ? `<small>${esc(what)}</small>` : ''}</span>${show(x.mark)}</li>`;
  };
  const flow = (mark) => sg(won(mark));
  function ranks() {
    const buy = kind === 'buy', list = ranked(buy ? `${who} 순매수` : KIND[kind]), first = list[0] && (data.what[list[0].text]?.[1] || list[0].text);
    const [head, sub] = !first ? ['아직 자료가 없어요', ''] : {
      up: () => [`최근 1개월 동안 ${josa(first, '이', '가')} 가장 많이 올랐어요`, '지난 한 달의 기록이에요. 앞으로도 오른다는 뜻은 아니에요.'],
      down: () => [`최근 1개월 동안 ${josa(first, '이', '가')} 가장 많이 내렸어요`, '지난 한 달의 기록이에요. 값이 싸졌다는 뜻은 아니에요.'],
      vol: () => [`${josa(first, '이', '가')} 가장 많이 거래됐어요`, '하루 동안 사고판 금액이에요.'],
      buy: () => [`${josa(who, '은', '는')} ${josa(first, '을', '를')} 가장 많이 샀어요`, '최근 1주 동안 산 금액에서 판 금액을 뺀 값이에요.'] }[kind]();
    $('#eh').textContent = head;
    $('#es').textContent = sub;
    if ($('#ew')) $('#ew').hidden = !buy;
    $$('#ek button').forEach((b) => b.setAttribute('aria-pressed', b.dataset.rk === kind));
    $$('#ew button').forEach((b) => b.setAttribute('aria-pressed', b.dataset.who === who));
    $('#el').innerHTML = list.map((x, i) => line(x, i, buy ? flow : kind === 'vol' ? (v) => `<span class="n">${esc(won(v))}</span>` : sg)).join('');
    $('#ef').innerHTML = buy ? `<button class="more gap-s" data-sell>${josa(who, '이', '가')} 많이 판 ETF 보기</button>`
      : `<p class="sub note">${term('시가총액', 'cap')}이 1,000억 원을 넘는 ETF만 봤어요.${kind === 'vol' ? '' : ' 2배로 움직이거나 거꾸로 움직이는 ETF와 커버드콜 ETF는 뺐어요.'}</p>`;
  }

  /* ---- 누르는 곳 ---- */
  root.addEventListener('click', (e) => {
    const b = e.target.closest('button'), d = b?.dataset;
    if (!b) return;
    if (d.sec) sector(d.sec);
    else if ('rest' in d) { seen = 'rank'; press($('#vw [data-v=rank]')); sectors(); }
    else if (d.rk) { kind = d.rk; ranks(); }
    else if (d.who) { who = d.who; ranks(); }
    else if ('sell' in d) open(`${josa(who, '이', '가')} 많이 판 ETF`, '최근 1주 동안 산 금액에서 판 금액을 뺀 값이에요.', `<ol class="rows rank">${ranked(`${who} 순매도`).map((x, i) => line(x, i, flow)).join('')}</ol>`);
    else if (d.v) {
      const id = b.parentNode.id;
      press(b);
      if (id === 'fp') { fields(+d.v); return; }
      if (id === 'mk') market = +d.v; else if (id === 'sp') per = +d.v; else seen = d.v;
      sectors();
    }
  });
  let width = 0;
  const card = $('#sh').closest('.card');
  new ResizeObserver(() => { if (card.clientWidth && card.clientWidth !== width) { width = card.clientWidth; sectors(); } }).observe(card);
  fields(3);
  ranks();

  /* ---- 늦게 오는 값: 미국 변동성지수 ---- */
  $$('[data-load]').forEach(async (li) => {
    let words = '';
    try { const got = await fetch(li.dataset.load); if (got.ok && !got.redirected) words = await got.text(); } catch { /* 아래에서 알린다 */ }
    const made = new DOMParser().parseFromString(words, 'text/html'), value = $('b', made), rest = $('section', made);
    if (!value) { $('[role=status]', li).textContent = '아직 자료가 없어요'; return; }
    $('[role=status]', li).replaceWith(value);
    $('#s-abroad').content.append(rest);
  });
})();
