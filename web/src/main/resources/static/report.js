// 그래프와 색칠한 표. 작업 서버가 계산한 값을 그대로 그린다. 돈으로 보여 줄 때는 첫날을 100만 원으로 맞춘다.
// 막대그래프와 색칠한 표는 같은 화면에 있는 표의 글자를 읽어서 그리므로, 그래프를 못 그려도 값은 표에 남는다.
(() => {
  const NS = 'http://www.w3.org/2000/svg', { $, $$, press } = ui;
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
  const short = (x, digits) => { const t = Math.abs(x * 100).toFixed(digits); return (x < 0 && +t ? '-' : '') + t; };
  const day = (d) => `${+d.slice(0, 4)}년 ${+d.slice(5, 7)}월 ${+d.slice(8)}일`;
  const watch = (box, draw) => {                                    // 너비가 바뀔 때만 다시 그린다
    let width = 0;
    new ResizeObserver(() => { if (Math.abs(box.clientWidth - width) > 1) { width = box.clientWidth; draw(); } }).observe(box);
  };

  /* ---- 선 그래프. data-unit은 money(첫날이 100만 원), percent, 아니면 소수점 아래 자릿수 ---- */
  function line(box) {
    if (box.cut) return;
    const names = JSON.parse(box.dataset.names || '["이 전략","평균"]'), unit = box.dataset.unit || 'money', range = box.dataset.range && JSON.parse(box.dataset.range);
    const money = unit === 'money', percent = unit === 'percent', digits = +unit || 0;
    const plain = (v, least) => v.toLocaleString('ko-KR', { minimumFractionDigits: least, maximumFractionDigits: digits });
    const say = (v) => money ? `${Math.round(v)}만 원` : percent ? `${v.toFixed(1)}%` : range ? `${plain(v, 0)}점` : plain(v, digits);
    const source = JSON.parse(box.dataset.line), lines = names.length > 1 ? [1, 2] : [1];
    if (source.length < 2) return;
    let data, x, y, n, at, cursor, dots;
    const tip = html('div', undefined, 'tip');
    tip.hidden = true;
    box.tabIndex = 0;

    function cut(days) {                                            // days가 없으면 전체
      const from = days ? Math.max(0, source.length - (money ? 1 : 0) - days) : 0, first = source[from];
      data = source.slice(from).map(([d, ...v]) => [d, ...v.map((a, i) => money ? a / first[i + 1] * 100 : percent ? a * 100 : a)]);
      n = data.length; at = n - 1;
      if (box.clientWidth) paint();
      return [data[0], data[n - 1]];
    }

    function labels(W, R) {                                         // 가로축: 짧으면 날짜, 길면 해, 나머지는 달
      const years = +data[n - 1][0].slice(0, 4) - +data[0][0].slice(0, 4) >= 2, size = years ? 4 : 7, out = [];
      if (n < 30) data.forEach((d, i) => { if (i % 5 === 2) out.push([i, `${+d[0].slice(5, 7)}월 ${+d[0].slice(8)}일`]); });
      else data.forEach((d, i) => { if (i && d[0].slice(0, size) !== data[i - 1][0].slice(0, size)) out.push([i, years ? `${d[0].slice(0, 4)}년` : `${+d[0].slice(5, 7)}월`]); });
      const gap = years || n < 30 ? 62 : W < 600 ? 46 : 38;
      let last = -99;
      return out.filter(([i]) => { const p = x(i); if (p < 14 || p > W - R - 12 || p - last < gap) return false; last = p; return true; });
    }

    function paint() {
      const W = box.clientWidth, H = Math.min(W < 600 ? 250 : 999, +box.dataset.height || 320), T = 12, B = 30;
      const values = data.flatMap((d) => lines.map((k) => d[k]));
      let [lo, hi] = range || [Math.min(...values, ...(money ? [100] : percent ? [0] : [])), Math.max(...values, ...(money ? [100] : percent ? [0] : []))];
      const pad = range ? 0 : (hi - lo) * .05 || 1;
      lo -= percent || !pad ? 0 : pad; hi += percent ? 0 : pad;
      if (percent) lo *= 1.06;
      const raw = (hi - lo) / (H / 48), ten = 10 ** Math.floor(Math.log10(raw)), step = range ? 25 : [1, 2, 5, 10].map((k) => k * ten).find((k) => k >= raw * .9);
      const tick = (v) => money ? `${Math.round(v).toLocaleString('ko-KR')}만` : percent ? `${Math.round(v) || 0}%` : (+v.toFixed(6) || 0).toLocaleString('ko-KR');
      const R = range ? 34 : Math.max(44, 12 + 8.5 * Math.max(tick(lo).length, tick(hi).length));
      x = (i) => 4 + (W - R - 10) * i / (n - 1);
      y = (v) => T + (H - T - B) * (1 - (v - lo) / (hi - lo));
      const root = svg('svg', { viewBox: `0 0 ${W} ${H}`, height: H, role: 'img', 'aria-label':
        `${box.dataset.title} 그래프. ${day(data[n - 1][0])} ${lines.map((k) => `${names[k - 1]} ${say(data[n - 1][k])}`).join(', ')}` });
      const base = money ? 100 : percent ? 0 : null;
      for (let v = Math.ceil(lo / step - 1e-9) * step; v <= hi + 1e-9; v += step) {
        root.append(svg('line', { class: 'grid', x1: 0, x2: W - R, y1: y(v), y2: y(v) }), svg('text', { x: W, y: y(v) + 5, 'text-anchor': 'end' }, tick(v)));
      }
      if (base !== null) root.append(svg('line', { class: 'base', x1: 0, x2: W - R, y1: y(base), y2: y(base) }));
      labels(W, R).forEach(([i, words]) => root.append(svg('text', { x: x(i), y: H - 5, 'text-anchor': 'middle' }, words)));
      const thin = Math.ceil(n / 400), path = (k) => data.map((d, i) => i % thin && i < n - 1 ? '' : `${x(i).toFixed(1)} ${y(d[k]).toFixed(1)}`).filter(Boolean).join('L');
      if (percent) root.append(svg('path', { class: 'a1', d: `M${x(0)} ${y(0)}L${path(1)}L${x(n - 1)} ${y(0)}z` }));
      for (const k of [...lines].reverse()) {
        root.append(svg('path', { class: `s${k}`, d: `M${path(k)}` }), svg('circle', { class: `d${k}`, cx: x(n - 1), cy: y(data[n - 1][k]), r: 6 }));
      }
      cursor = svg('g', { visibility: 'hidden' });
      dots = lines.map((k) => svg('circle', { class: `d${k}`, r: 5.5 }));
      cursor.append(svg('line', { class: 'cur', y1: T, y2: H - B }), ...dots);
      root.append(cursor);
      tip.hidden = true;
      box.replaceChildren(root, tip);
      box.onpointermove = box.onpointerdown = (e) => show(Math.round((e.clientX - box.getBoundingClientRect().left - 4) / (W - R - 10) * (n - 1)));
    }

    function show(i) {
      at = Math.max(0, Math.min(n - 1, i));
      const d = data[at], px = x(at), W = box.clientWidth;
      cursor.setAttribute('visibility', 'visible');
      cursor.firstChild.setAttribute('x1', px); cursor.firstChild.setAttribute('x2', px);
      dots.forEach((dot, k) => { dot.setAttribute('cx', px); dot.setAttribute('cy', y(d[k + 1])); });
      tip.replaceChildren(day(d[0]), ...lines.map((k) => { const row = html('span', `${names[k - 1]} `); row.append(html('b', say(d[k]))); return row; }));
      tip.hidden = false;
      const w = tip.offsetWidth;
      tip.style.transform = `translate(${Math.max(0, Math.min(W - w, px > W / 2 ? px - w - 14 : px + 14))}px,12px)`;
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
  const cells = (id) => $$(`#${id} tbody tr`).map((tr) => [...tr.cells].map((c) => c.textContent.trim()));
  function bar(left, zero, w, h, up, cls) {
    h = Math.max(1.5, h);
    const q = Math.min(4, h, w / 2);
    return svg('path', { class: cls, d: up ? `M${left} ${zero}v${-(h - q)}q0 ${-q} ${q} ${-q}h${w - 2 * q}q${q} 0 ${q} ${q}v${h - q}z`
      : `M${left} ${zero}v${h - q}q0 ${q} ${q} ${q}h${w - 2 * q}q${q} 0 ${q} ${-q}v${-(h - q)}z` });
  }
  function bars(box) {
    const gap = box.dataset.kind === 'gap', rows = cells(box.dataset.table).slice(-24), heads = $$(`#${box.dataset.table} thead th`).map((h) => h.textContent);
    const list = rows.map((r) => ({ key: r[0], words: r, v: gap ? [number(r[3])] : [number(r[1]), number(r[2])] }));
    watch(box, () => {
      const W = box.clientWidth, H = W < 420 ? 260 : Number(box.dataset.height) || 260, flat = list.flatMap((d) => d.v), hi = Math.max(0, ...flat), lo = Math.min(0, ...flat);
      const k = (H - 78) / (hi - lo || 1), zero = 24 + hi * k, slot = W / list.length;
      const w = gap ? Math.max(4, Math.min(34, slot - 8)) : Math.max(3, Math.min(22, (slot - 10) / 2));
      const root = svg('svg', { viewBox: `0 0 ${W} ${H}`, height: H, role: 'group', 'aria-label': box.dataset.title });
      list.forEach((d, i) => {
        const mid = i * slot + slot / 2, words = `${d.key}  ${d.words.slice(1).map((v, j) => `${heads[j + 1]} ${v}`).join(', ')}`;
        const g = svg('g', { tabindex: 0, role: 'img', 'aria-label': words });
        g.append(svg('title', {}, words), svg('rect', { class: 'hit', x: i * slot, y: 0, width: slot, height: H, rx: 8 }));
        d.v.forEach((v, j) => g.append(bar(gap ? mid - w / 2 : j ? mid + 1 : mid - w - 1, zero, w, Math.abs(v) * k, v >= 0, gap ? (v >= 0 ? 'pos' : 'neg') : `p${j + 1}`)));
        if (slot > (gap ? 34 : 56)) {
          const v = d.v[0];
          g.append(svg('text', { class: 'l', x: gap ? mid : mid - 1 - w / 2, y: v >= 0 ? zero - v * k - 7 : zero - v * k + 18 }, short(v, gap ? 0 : 1)));
        }
        if (i % Math.ceil(list.length * 38 / W) === 0) g.append(svg('text', { x: mid, y: H - 5 }, d.key.length > 4 ? `${+d.key.slice(5, 7)}월` : `${d.key}년`));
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
        row.append(html('th', `${year}년`));
        for (let i = 1; i <= 12; i++) {
          const got = months.get(`${year}-${String(i).padStart(2, '0')}`), cell = html('td', got ? short(number(got[col]), 1) : '');
          if (got) wash(cell, number(got[col]) >= 0 ? 'up' : 'down', Math.min(40, Math.abs(number(got[col])) * (gap ? 800 : 420)));
          row.append(cell);
        }
        if (years.size) row.append(html('td', years.has(year) ? short(number(years.get(year)[col]), 1) : '', 'tot'));
      });
      box.replaceChildren(table);
    };
    draw(false);
    $$('[data-gap]').forEach((button) => button.addEventListener('click', () => { press(button); draw(button.dataset.gap === 'true'); }));
  }

  const draw = (root) => $$('.plot[data-line]', root).forEach(line);
  draw(document);
  ui.drawers.push(draw);                                             // 창을 열 때도 그린다
  $$('.bars').forEach(bars);
  $$('.heat').forEach(heat);
  $$('.cr td').forEach((cell) => { const c = parseFloat(cell.textContent); if (!isNaN(c)) wash(cell, c < 0 ? 'down' : 'brand', c * c * 42); });

  /* ---- 기간 고르기: 같은 카드 안의 그래프를 좁히고 금액을 다시 적는다 ---- */
  $$('[data-span]').forEach((button) => button.addEventListener('click', () => {
    const card = button.closest('section'), [first, last] = $('.plot', card).cut(+button.dataset.span);
    press(button);
    $$('[data-end]', card).forEach((b) => { b.textContent = `${Math.round(last[+b.dataset.end])}만 원`; });
    $$('[data-from]', card).forEach((b) => { b.textContent = `${+first[0].slice(0, 4)}년 ${+first[0].slice(5, 7)}월`; });
  }));
})();
