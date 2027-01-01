// 그래프와 색칠한 표. 작업 서버가 계산한 값을 그대로 그린다. 기간을 좁혀 볼 때만 그 기간의 첫날을 0%로 다시 맞춘다.
// 막대그래프와 색칠한 표는 같은 화면에 있는 표의 글자를 읽어서 그리므로, 그래프를 못 그려도 값은 표에 남는다.
(() => {
  const NS = 'http://www.w3.org/2000/svg';
  const all = (selector, root = document) => [...root.querySelectorAll(selector)];
  const svg = (tag, attrs = {}, text) => {
    const node = document.createElementNS(NS, tag);
    for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v);
    if (text !== undefined) node.textContent = text;
    return node;
  };
  const html = (tag, text, cls) => {
    const node = document.createElement(tag);
    if (text !== undefined) node.textContent = text;
    if (cls) node.className = cls;
    return node;
  };
  const number = (text) => parseFloat(text) / 100;                 // "-35.0%", "+3.4%p"
  const short = (x, digits) => { const t = Math.abs(x * 100).toFixed(digits); return (x < 0 && +t ? '−' : '') + t; };
  const percent = (x, digits = 1) => `${short(x, digits)}%`;
  const day = (d) => `${+d.slice(0, 4)}년 ${+d.slice(5, 7)}월 ${+d.slice(8)}일`;
  const watch = (box, draw) => {                                    // 너비가 바뀔 때만 다시 그린다
    let width = 0;
    new ResizeObserver(() => { if (Math.abs(box.clientWidth - width) > 1) { width = box.clientWidth; draw(); } }).observe(box);
  };

  /* ---- 선 그래프 ---- */
  function line(box) {
    const names = box.dataset.names ? JSON.parse(box.dataset.names) : ['전략', '벤치마크'];
    const low = box.classList.contains('low'), title = box.dataset.title || '누적 수익률';
    const level = box.dataset.unit, range = box.dataset.range && JSON.parse(box.dataset.range);   // unit이 있으면 수익률이 아니라 값 그대로 그린다
    const say = level ? (v) => v.toLocaleString('ko-KR', { minimumFractionDigits: +level, maximumFractionDigits: +level }) : percent;
    const source = JSON.parse(box.dataset.equity || box.dataset.drawdown), lines = names.length > 1 ? [1, 2] : [1];
    if (source.length < 2) return;
    let data, x, y, n, at, cursor, dots;
    const tip = html('div', undefined, 'tip');
    tip.hidden = true;
    box.tabIndex = 0;

    function cut(days) {                                            // days가 없으면 전체
      if (level) { data = source; n = data.length; at = n - 1; return; }
      const from = days ? Math.max(0, source.length - 1 - days) : 0, first = source[from];
      data = source.slice(from).map(([d, a, b]) => days ? [d, a / first[1] - 1, b / first[2] - 1] : [d, a - 1, b - 1]);
      n = data.length; at = n - 1;
      if (box.clientWidth) paint();
      return [data[0], data[n - 1]];
    }

    function paint() {
      const W = box.clientWidth, small = W < 600, H = low ? (small ? 130 : 160) : Math.max(+box.dataset.height || (small ? 240 : 330), Math.min(420, Math.round(W * .28)));
      const values = data.flatMap((d) => lines.map((k) => d[k]));
      let [lo, hi] = range || (level ? [Math.min(...values), Math.max(...values)] : [Math.min(0, ...values), Math.max(0, ...values)]);
      const pad = range ? 0 : (hi - lo) * 0.06 || 0.01;
      lo -= level || lo < 0 ? pad : 0; hi += level || hi > 0 ? pad : 0;
      const R = hi > 9.9 ? 62 : 52, T = 10, B = 26, raw = (hi - lo) / (H > 260 ? 5 : 3), ten = 10 ** Math.floor(Math.log10(raw));
      const step = [1, 2, 5, 10].map((k) => k * ten).find((k) => k >= raw);
      x = (i) => i / (n - 1) * (W - R - 6) + 1;
      y = (v) => T + (hi - v) / (hi - lo) * (H - T - B);
      const root = svg('svg', { viewBox: `0 0 ${W} ${H}`, height: H, role: 'img', 'aria-label':
        `${title} 그래프. ${day(data[n - 1][0])} ${lines.map((k) => `${names[k - 1]} ${say(data[n - 1][k])}`).join(', ')}.` });
      for (let v = Math.ceil(lo / step - 1e-9) * step; v <= hi + 1e-9; v += step) {
        const zero = !level && Math.abs(v) < step / 9;
        root.append(svg('line', { class: zero ? 'zero' : 'grid', x1: 0, x2: W - R, y1: y(v), y2: y(v) }),
          svg('text', { x: W, y: y(v) + 4, 'text-anchor': 'end' }, level ? (v || 0).toLocaleString('ko-KR') : zero ? '0%' : percent(v, step < 0.01 ? 1 : 0)));
      }
      const years = +data[n - 1][0].slice(0, 4) - +data[0][0].slice(0, 4) >= 2, size = years ? 4 : 7, ticks = [];
      data.forEach((d, i) => { if (i && d[0].slice(0, size) !== data[i - 1][0].slice(0, size)) ticks.push(i); });
      const every = Math.ceil(ticks.length * 64 / W);
      ticks.filter((_, k) => k % every === 0).forEach((i) => {
        if (x(i) > 8 && x(i) < W - R - 14) {
          const d = data[i][0];
          root.append(svg('text', { x: x(i), y: H - 4, 'text-anchor': 'middle' }, years ? `'${d.slice(2, 4)}` : `${+d.slice(5, 7)}월`));
        }
      });
      const thin = Math.ceil(n / 900), path = (k) => data.map((d, i) => i % thin && i < n - 1 ? '' : `${x(i).toFixed(1)} ${y(d[k]).toFixed(1)}`)
        .filter(Boolean).join('L');
      if (low) root.append(svg('path', { class: 'a1', d: `M${x(0)} ${y(0)}L${path(1)}L${x(n - 1)} ${y(0)}z` }));
      for (const k of [...lines].reverse()) {
        root.append(svg('path', { class: `s${k}`, d: `M${path(k)}` }));
        if (!low) root.append(svg('circle', { class: `d${k}`, cx: x(n - 1), cy: y(data[n - 1][k]), r: 4.5 }));
      }
      cursor = svg('g', { visibility: 'hidden' });
      dots = lines.map((k) => svg('circle', { class: `d${k}`, r: 4.5 }));
      cursor.append(svg('line', { class: 'cur', y1: T, y2: H - B }), ...dots);
      root.append(cursor);
      tip.hidden = true;
      box.replaceChildren(root, tip);
      box.onpointermove = box.onpointerdown = (e) => show(Math.round((e.clientX - box.getBoundingClientRect().left - 1) / (W - R - 6) * (n - 1)));
    }

    function show(i) {
      at = Math.max(0, Math.min(n - 1, i));
      const d = data[at], px = x(at);
      cursor.setAttribute('visibility', 'visible');
      cursor.firstChild.setAttribute('x1', px); cursor.firstChild.setAttribute('x2', px);
      dots.forEach((dot, k) => { dot.setAttribute('cx', px); dot.setAttribute('cy', y(d[k + 1])); });
      tip.replaceChildren(day(d[0]), ...names.slice(0, 2).map((name, k) => {
        const row = html('div'); row.append(html('b', say(d[k + 1])), name); return row;
      }));
      tip.hidden = false;
      const right = px + 14 + tip.offsetWidth > box.clientWidth;
      tip.style.left = `${right ? Math.max(0, px - tip.offsetWidth - 14) : px + 14}px`;
    }
    const hide = () => { tip.hidden = true; if (cursor) cursor.setAttribute('visibility', 'hidden'); };
    box.onpointerleave = hide;
    box.onblur = hide;
    box.onfocus = () => { if (box.matches(':focus-visible')) show(at); };
    box.onkeydown = (e) => {
      const move = { ArrowLeft: -1, ArrowRight: 1, PageUp: -20, PageDown: 20 }[e.key];
      if (move) { e.preventDefault(); show(at + move); }
    };
    cut();
    watch(box, paint);
    box.cut = cut;
  }

  /* ---- 막대그래프: 표에서 읽는다. gap은 차이 하나, pair는 나란히 둘 ---- */
  const cells = (id) => all(`#${id} tbody tr`).map((tr) => [...tr.cells].map((c) => c.textContent.trim()));
  function bar(left, zero, w, h, up, cls) {
    h = Math.max(1.5, h);
    const q = Math.min(3, h);
    return svg('path', { class: cls, d: up ? `M${left} ${zero}v${-(h - q)}q0 ${-q} ${q} ${-q}h${w - 2 * q}q${q} 0 ${q} ${q}v${h - q}z`
      : `M${left} ${zero}v${h - q}q0 ${q} ${q} ${q}h${w - 2 * q}q${q} 0 ${q} ${-q}v${-(h - q)}z` });
  }
  function bars(box) {
    const gap = box.dataset.kind === 'gap', rows = cells(box.dataset.table).slice(-24), heads = all(`#${box.dataset.table} thead th`).map((h) => h.textContent);
    const list = rows.map((r) => ({ key: r[0], words: r, v: gap ? [number(r[3])] : [number(r[1]), number(r[2])] }));
    watch(box, () => {
      const W = box.clientWidth, H = gap ? 230 : 250, flat = list.flatMap((d) => d.v), hi = Math.max(0, ...flat), lo = Math.min(0, ...flat);
      const k = (H - 66) / (hi - lo || 1), zero = 22 + hi * k, slot = W / list.length;
      const w = gap ? Math.max(4, Math.min(24, slot - 6)) : Math.max(3, Math.min(20, (slot - 8) / 2));
      const root = svg('svg', { viewBox: `0 0 ${W} ${H}`, height: H, role: 'group', 'aria-label': box.dataset.title });
      list.forEach((d, i) => {
        const mid = i * slot + slot / 2, words = `${d.key}  ${d.words.slice(1).map((v, j) => `${heads[j + 1]} ${v}`).join(', ')}`;
        const g = svg('g', { tabindex: 0, role: 'img', 'aria-label': words });
        g.append(svg('title', {}, words), svg('rect', { class: 'hit', x: i * slot, y: 0, width: slot, height: H }));
        d.v.forEach((v, j) => g.append(bar(gap ? mid - w / 2 : j ? mid + 1 : mid - w - 1, zero, w, Math.abs(v) * k, v >= 0, gap ? (v >= 0 ? 'pos' : 'neg') : `p${j + 1}`)));
        if (slot > (gap ? 24 : 44)) {
          const v = d.v[0], text = svg('text', { class: 'l', x: gap ? mid : mid - 1 - w / 2, y: v >= 0 ? zero - v * k - 7 : zero - v * k + 16 }, short(v, gap ? 0 : 1));
          g.append(text);
        }
        if (i % Math.ceil(list.length * 30 / W) === 0) g.append(svg('text', { x: mid, y: H - 4 }, d.key.length > 4 ? `${+d.key.slice(5, 7)}월` : `'${d.key.slice(2)}`));
        root.append(g);
      });
      root.append(svg('line', { class: 'axis', x1: 0, x2: W, y1: zero, y2: zero }));
      box.replaceChildren(root);
    });
  }

  /* ---- 색칠한 표 ---- */
  const wash = (cell, color, strength) => { cell.style.background = `color-mix(in srgb, var(--${color}) ${Math.round(strength)}%, transparent)`; };
  function heat(box) {
    const months = new Map(cells(box.dataset.table).map((r) => [r[0], r])), years = new Map(box.dataset.years ? cells(box.dataset.years).map((r) => [r[0], r]) : []);
    const draw = (gap) => {
      const table = html('table', undefined, 'hm'), head = table.createTHead().insertRow(), body = table.createTBody(), col = gap ? 3 : 1;
      head.append(html('th'), ...Array.from({ length: 12 }, (_, i) => html('th', `${i + 1}월`)), ...(years.size ? [html('th', '한 해')] : []));
      [...new Set([...months.keys()].map((m) => m.slice(0, 4)))].reverse().forEach((year) => {
        const row = body.insertRow();
        row.append(html('th', year));
        for (let i = 1; i <= 12; i++) {
          const got = months.get(`${year}-${String(i).padStart(2, '0')}`), cell = html('td', got ? short(number(got[col]), 1) : '');
          if (got) wash(cell, number(got[col]) >= 0 ? 'up' : 'down', Math.min(46, Math.abs(number(got[col])) * (gap ? 900 : 480)));
          row.append(cell);
        }
        if (years.size) row.append(html('td', years.has(year) ? short(number(years.get(year)[col]), 1) : '', 'tot'));
      });
      box.replaceChildren(table);
    };
    draw(false);
    all('[data-gap]').forEach((button) => button.addEventListener('click', () => { press(button); draw(button.dataset.gap === 'true'); }));
  }
  /* ---- 업종 히트맵: 업종을 먼저 나누고 그 안에 종목을 시가총액만큼 넣는다 ---- */
  function squares(items, { x, y, w, h }, place) {                  // 큰 것부터 넣으며 네모가 길쭉해지지 않게 줄을 바꾼다
    let left = items.reduce((sum, d) => sum + d.size, 0);
    for (let i = 0; i < items.length;) {
      const side = Math.min(w, h), k = w * h / left, row = [];
      let sum = 0, worst = Infinity;
      for (let j = i; j < items.length; j++) {
        const thick = (sum + items[j].size) * k / side;
        const now = Math.max(...[...row, items[j]].map((d) => { const long = d.size * k / thick; return Math.max(long / thick, thick / long); }));
        if (now > worst) break;
        row.push(items[j]); sum += items[j].size; worst = now;
      }
      const thick = sum * k / side;
      let at = 0;
      for (const d of row) {
        const long = d.size * k / thick;
        place(d, w >= h ? { x, y: y + at, w: thick, h: long } : { x: x + at, y, w: long, h: thick });
        at += long;
      }
      if (w >= h) { x += thick; w -= thick; } else { y += thick; h -= thick; }
      left -= sum; i += row.length;
    }
  }
  const SPANS = ['1일', '1주', '1개월', '6개월'], STEPS = [[1, 2, 3], [2, 4, 7], [4, 8, 15], [10, 25, 50]];   // 기간마다 색이 짙어지는 등락률(%)
  function treemap(box) {
    const section = box.closest('section'), maps = JSON.parse(box.dataset.heat), tables = all('table', section), legend = section.querySelector('.legend');
    const tip = html('div', undefined, 'tip map-tip'), gap = 1;
    let market = 0, span = 0;
    const shade = (text) => {
      const v = parseFloat(text), level = STEPS[span].filter((s, i, all) => Math.abs(v) >= (s + (all[i - 1] || 0)) / 2).length;   // 가까운 칸의 색
      return isNaN(v) || !level ? 'z' : (v > 0 ? 'u' : 'd') + level;
    };
    const wide = (text) => [...text].reduce((sum, c) => sum + (c > '\u2e80' ? 0.95 : 0.62), 0);   // 글자 크기 1일 때의 너비
    const put = (node, r) => { for (const [k, v] of [['left', r.x], ['top', r.y], ['width', r.w], ['height', r.h]]) node.style[k] = `${v}px`; };
    const info = (name) => {                                          // 업종 지수의 값은 표에서 읽는다
      const table = tables[market], row = all('tbody tr', table).find((tr) => tr.cells[0].lastChild.textContent.trim() === name);
      return row && [...row.cells].slice(1).map((c, i) => [table.tHead.rows[0].cells[i + 1].textContent, c.textContent]);
    };
    function tell(node, title, small, rows) {
      const list = html('dl');
      rows.forEach(([k, v]) => list.append(html('dt', k), html('dd', v, /^\+/.test(v) ? 'plus' : /^-./.test(v) ? 'minus' : '')));
      tip.replaceChildren(html('b', title), html('small', small), list);
      tip.hidden = false;
      const a = node.getBoundingClientRect(), b = box.getBoundingClientRect(), right = a.right - b.left + 8;
      const x = right + tip.offsetWidth <= b.width ? right : a.left - b.left - tip.offsetWidth - 8;
      tip.style.left = `${Math.max(0, Math.min(b.width - tip.offsetWidth, x))}px`;
      tip.style.top = `${Math.max(0, Math.min(b.height - tip.offsetHeight, a.top - b.top))}px`;
    }
    function tile([name, size, ...moves], sector, r) {
      const node = html('i', undefined, `t ${shade(moves[span])}`), w = r.w - gap - 6, h = r.h - gap - 4, move = moves[span];
      put(node, { x: r.x, y: r.y, w: Math.max(1, r.w - gap), h: Math.max(1, r.h - gap) });
      const big = Math.min(30, w / wide(name), h / 2.5, 10 + Math.sqrt(w * h) / 12);
      const fits = w >= wide(move) * 11, two = Math.min(14, 1.9 * w / (wide(name) + 1), h / 3.7);   // 한 줄에 안 들어가면 이름을 두 줄로 나눈다
      if (big >= 11) {
        const b = html('b', name), s = html('span', move);
        b.style.fontSize = `${big}px`; s.style.fontSize = `${Math.max(11, Math.min(big * .8, w / wide(move)))}px`;
        node.append(b, ...(fits ? [s] : []));
      } else if (two >= 11) {
        const b = html('b', name, 'twice'), s = html('span', move);
        b.style.fontSize = `${two}px`; b.style.width = `${w}px`;
        node.append(b, ...(fits ? [s] : []));
      } else if (w / wide(name) >= 11 && h >= 13) { node.append(html('b', name)); } else if (fits && h >= 13) { node.append(html('span', move)); }
      node.tell = () => tell(node, name, `${sector}, 시가총액 ${size}`, SPANS.map((k, i) => [k, moves[i]]));
      return node;
    }
    function paint() {
      const W = box.clientWidth, H = W < 600 ? Math.round(W * 2.4) : Math.max(460, Math.min(760, Math.round(W * .44))), root = html('div', undefined, 'tiles');
      if (!W) return;
      const worth = (rows) => rows.map((row) => ({ row, size: amount(row[1]) }));
      const sectors = Object.entries(maps[market].sectors).map(([name, rows]) => { const list = worth(rows); return { name, list, size: list.reduce((s, d) => s + d.size, 0) }; })
        .sort((a, b) => b.size - a.size);                              // DB가 업종의 차례를 바꿔 놓는다
      box.style.height = `${H}px`;
      squares(sectors, { x: 0, y: 0, w: W + 3, h: H + 3 }, (sector, r) => {
        const inner = { x: r.x, y: r.y, w: r.w - 3, h: r.h - 3 }, label = inner.h >= 44 && inner.w >= 34 ? 22 : 0;
        if (label) {
          const words = info(sector.name), head = html('button', undefined, 's'), move = words && words.find(([k]) => k === SPANS[span]);
          head.type = 'button';
          head.append(html('b', sector.name));
          if (move && inner.w > wide(sector.name) * 14 + 62) head.append(html('span', move[1], move[1][0] === '-' ? 'down' : 'up'));
          put(head, { ...inner, h: label });
          head.tell = () => tell(head, sector.name, `업종 지수, ${sector.list.length}종목 표시`, words || []);
          root.append(head);
        }
        squares(sector.list, { x: inner.x, y: inner.y + label, w: inner.w + gap, h: inner.h - label + gap }, (d, at) => root.append(tile(d.row, sector.name, at)));
      });
      tip.hidden = true;
      box.replaceChildren(root, tip);
      box.setAttribute('role', 'group');
      box.setAttribute('aria-label', `${maps[market].market} 업종별 히트맵, ${SPANS[span]} 등락률. 같은 값을 표 보기에서 읽을 수 있습니다.`);
      const [a, b, c] = STEPS[span];
      legend.replaceChildren(...[['d3', `-${c}%`], ['d2', `-${b}%`], ['d1', `-${a}%`], ['z', '0%'], ['u1', `+${a}%`], ['u2', `+${b}%`], ['u3', `+${c}%`]].map(([cls, text]) => html('span', text, cls)));
    }
    const over = (e) => { const node = e.target.closest('.t, .s'); if (node && box.contains(node)) node.tell(); else tip.hidden = true; };
    box.addEventListener('pointerover', over);
    box.addEventListener('pointerdown', over);
    box.addEventListener('focusin', (e) => { if (e.target.matches(':focus-visible')) over(e); });
    box.addEventListener('focusout', () => { tip.hidden = true; });
    box.addEventListener('pointerleave', () => { tip.hidden = true; });
    all('[data-market]', section).forEach((b) => b.addEventListener('click', () => { market = +b.dataset.market; press(b); paint(); }));
    all('[data-span]', section).forEach((b) => b.addEventListener('click', () => { span = +b.dataset.span; press(b); paint(); }));
    const view = (name) => {
      section.querySelector('.map-view').hidden = name !== 'map';
      section.querySelector('.table-view').hidden = name === 'map';
      all('[data-for]', section).forEach((g) => { g.hidden = name !== 'map'; });
    };
    all('[data-view]', section).forEach((b) => b.addEventListener('click', () => { press(b); view(b.dataset.view); }));
    section.querySelector('.tools').hidden = false;
    view('map');
    watch(box, paint);
  }
  const amount = (text) => parseFloat(text.replace(/,/g, '')) * (text.endsWith('조') ? 10000 : 1);  // 억 원

  /* ---- 나중에 오는 칸 ---- */
  async function load(card) {
    let words = '';
    try { const got = await fetch(card.dataset.load); if (got.ok && !got.redirected) words = await got.text(); } catch { /* 아래에서 알린다 */ }
    const made = all('article', new DOMParser().parseFromString(words, 'text/html'));
    if (!made.length) { card.querySelector('[role=status]').textContent = '값을 받지 못했습니다. 잠시 뒤에 새로 고쳐 주세요.'; return; }
    card.replaceWith(...made);
    made.flatMap((x) => all('.chart', x)).forEach(line);
  }
  const press = (button) => all('button', button.parentElement).forEach((b) => b.setAttribute('aria-pressed', b === button));

  all('.chart').forEach(line);
  all('.bars').forEach(bars);
  all('.heat').forEach(heat);
  all('.cr td').forEach((cell) => { const c = parseFloat(cell.textContent); if (!isNaN(c)) wash(cell, c < 0 ? 'down' : 'brand', c * c * 42); });
  all('[data-left]').forEach((i) => { i.style.left = `${i.dataset.left}%`; });
  all('[data-width]').forEach((i) => { i.style.width = `${i.dataset.width}%`; });
  all('[data-grow]').forEach((i) => { i.style.flexGrow = i.dataset.grow.replace(/,/g, ''); });
  all('.tint').forEach((table) => {                                 // 칸마다 그 열에서 가장 큰 값에 견주어 칠한다
    const rows = all('tbody tr', table).map((tr) => all('td', tr));
    for (let k = 0; k < (rows[0] || []).length; k++) {
      const group = table.classList.contains('states') ? rows.flat() : rows.map((r) => r[k]);
      const values = group.map((c) => Math.abs(amount(c.textContent))).filter((v) => !isNaN(v)), most = Math.max(...values) || 1;
      rows.forEach((r) => { const v = amount(r[k].textContent); if (v && /^[+-]/.test(r[k].textContent)) wash(r[k], v > 0 ? 'up' : 'down', (Math.abs(v) / most) ** .6 * 40); });
    }
  });
  all('.map').forEach(treemap);
  all('[data-load]').forEach(load);
  for (const part of ['.track:not(.two-th)', '.track.two-th']) {
    const tracks = all(part), most = Math.max(...tracks.map((t) => Math.abs(parseFloat(t.dataset.value)))) || 1;
    tracks.forEach((t) => { t.firstElementChild.style.width = `${Math.abs(parseFloat(t.dataset.value)) / most * 100}%`; });
  }
  const now = document.getElementById('now'), than = document.getElementById('than');
  if (now) {
    const from = document.getElementById('from'), whole = [now.textContent, than.textContent, from.textContent], chart = document.querySelector('.band .chart');
    all('[data-days]').forEach((button) => button.addEventListener('click', () => {
      const days = +button.dataset.days, [first, last] = chart.cut(days);
      press(button);
      [now.textContent, than.textContent, from.textContent] = days ? [percent(last[1]), percent(last[2]), first[0]] : whole;
    }));
  }
})();
