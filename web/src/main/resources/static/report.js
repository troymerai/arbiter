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
    const source = JSON.parse(box.dataset.equity || box.dataset.drawdown);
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
      const values = data.flatMap((d) => [d[1], d[2]]);
      let [lo, hi] = range || (level ? [Math.min(...values), Math.max(...values)] : [Math.min(0, ...values), Math.max(0, ...values)]);
      const pad = range ? 0 : (hi - lo) * 0.06 || 0.01;
      lo -= level || lo < 0 ? pad : 0; hi += level || hi > 0 ? pad : 0;
      const R = hi > 9.9 ? 62 : 52, T = 10, B = 26, raw = (hi - lo) / (H > 260 ? 5 : 3), ten = 10 ** Math.floor(Math.log10(raw));
      const step = [1, 2, 5, 10].map((k) => k * ten).find((k) => k >= raw);
      x = (i) => i / (n - 1) * (W - R - 6) + 1;
      y = (v) => T + (hi - v) / (hi - lo) * (H - T - B);
      const root = svg('svg', { viewBox: `0 0 ${W} ${H}`, height: H, role: 'img', 'aria-label':
        `${title} 그래프. ${day(data[n - 1][0])} ${names[0]} ${say(data[n - 1][1])}, ${names[1]} ${say(data[n - 1][2])}.` });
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
      for (const k of [2, 1]) {
        root.append(svg('path', { class: `s${k}`, d: `M${path(k)}` }));
        if (!low) root.append(svg('circle', { class: `d${k}`, cx: x(n - 1), cy: y(data[n - 1][k]), r: 4.5 }));
      }
      cursor = svg('g', { visibility: 'hidden' });
      dots = [1, 2].map((k) => svg('circle', { class: `d${k}`, r: 4.5 }));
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
  const press = (button) => all('button', button.parentElement).forEach((b) => b.setAttribute('aria-pressed', b === button));

  all('.chart').forEach(line);
  all('.bars').forEach(bars);
  all('.heat').forEach(heat);
  all('.cr td').forEach((cell) => { const c = parseFloat(cell.textContent); if (!isNaN(c)) wash(cell, c < 0 ? 'down' : 'brand', c * c * 42); });
  all('[data-left]').forEach((i) => { i.style.left = `${i.dataset.left}%`; });
  all('[data-width]').forEach((i) => { i.style.width = `${i.dataset.width}%`; });
  all('[data-grow]').forEach((i) => { i.style.flexGrow = i.dataset.grow.replace(/,/g, ''); });
  const amount = (text) => parseFloat(text.replace(/,/g, '')) * (text.endsWith('조') ? 10000 : 1);  // 억 원
  all('.tint').forEach((table) => {                                 // 칸마다 그 열에서 가장 큰 값에 견주어 칠한다
    const rows = all('tbody tr', table).map((tr) => all('td', tr));
    for (let k = 0; k < (rows[0] || []).length; k++) {
      const group = table.classList.contains('states') ? rows.flat() : rows.map((r) => r[k]);
      const values = group.map((c) => Math.abs(amount(c.textContent))).filter((v) => !isNaN(v)), most = Math.max(...values) || 1;
      rows.forEach((r) => { const v = amount(r[k].textContent); if (v && /^[+-]/.test(r[k].textContent)) wash(r[k], v > 0 ? 'up' : 'down', (Math.abs(v) / most) ** .6 * 40); });
    }
  });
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
