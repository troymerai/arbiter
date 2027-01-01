// 누적 수익과 낙폭 그래프. 값은 작업 서버가 계산한 것을 그대로 그린다. 값의 표는 같은 화면의 기간별 표에 있다.
(() => {
  const NS = 'http://www.w3.org/2000/svg';
  const make = (tag, attrs, text) => {
    const node = document.createElementNS(NS, tag);
    for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v);
    if (text !== undefined) node.textContent = text;
    return node;
  };
  const percent = (v, digits = 1) => `${((v - 1) * 100).toFixed(digits)}%`;

  function draw(box) {
    const data = JSON.parse(box.dataset.equity);
    const names = box.dataset.names ? JSON.parse(box.dataset.names) : ['전략', '비교 기준'];
    const n = data.length;
    if (n < 2) return;
    const legend = document.createElement('div');
    legend.className = 'legend';
    names.forEach((name, i) => {
      const item = document.createElement('span'), key = document.createElement('i');
      key.className = `c${i + 1}`;
      item.append(key, name === '비교 기준' ? '비교 기준 (같은 종목군을 같은 금액씩)' : name);
      legend.append(item);
    });
    const svg = make('svg', { role: 'img', tabindex: 0, 'aria-label':
      `${box.dataset.title || '누적 수익'} 그래프. 마지막 날 ${names[0]} ${percent(data[n - 1][1])}, ${names[1]} ${percent(data[n - 1][2])}. 기간별 값은 표에 있다.` });
    const tip = document.createElement('div');
    tip.className = 'tip';
    tip.hidden = true;
    box.replaceChildren(legend, svg, tip);

    const values = data.flatMap(d => [d[1], d[2]]);
    let low = Math.min(...values), high = Math.max(...values);
    const pad = (high - low) * 0.06 || 0.05;
    low -= pad; high += pad;
    const step = [0.05, 0.1, 0.2, 0.25, 0.5, 1, 2, 5, 10, 50].find(s => (high - low) / s <= 6) || 100;
    let x, y, W, R, at = n - 1, cross;
    const H = box.classList.contains('low') ? 200 : 300, L = 48, T = 10, B = 26;
    const months = data[0][0].slice(0, 4) >= data[n - 1][0].slice(0, 4) - 1;  // 짧은 기간이면 달을 적는다

    function paint() {
      W = Math.max(svg.clientWidth, 260);
      const long = Math.max(...names.map(s => s.length)) * 13 + 12;
      R = long > 80 && W < 480 ? 12 : Math.max(long, 68);  // 좁은 화면에서는 긴 이름을 위쪽 범례에만 적는다
      x = i => L + i / (n - 1) * (W - L - R);
      y = v => T + (high - v) / (high - low) * (H - T - B);
      svg.setAttribute('viewBox', `0 0 ${W} ${H}`);
      svg.setAttribute('height', H);
      svg.replaceChildren();
      for (let k = Math.ceil(low / step); k * step <= high; k++) {
        const v = k * step, zero = Math.abs(v - 1) < 1e-9;
        svg.append(make('line', { class: zero ? 'zero' : 'grid', x1: L, x2: W - R, y1: y(v), y2: y(v) }),
          make('text', { x: L - 8, y: y(v) + 4, 'text-anchor': 'end' }, percent(v, 0)));
      }
      const cut = months ? 7 : 4;
      let used = -99;
      for (let i = 1; i < n; i++) {
        if (data[i][0].slice(0, cut) !== data[i - 1][0].slice(0, cut) && x(i) - used > 46) {
          used = x(i);
          svg.append(make('text', { x: used, y: H - 6 }, months ? `${+data[i][0].slice(5, 7)}월` : data[i][0].slice(0, 4)));
        }
      }
      const ends = [y(data[n - 1][1]), y(data[n - 1][2])];
      if (Math.abs(ends[0] - ends[1]) < 16) {
        const mid = (ends[0] + ends[1]) / 2, up = ends[0] <= ends[1] ? -8 : 8;
        ends[0] = mid + up; ends[1] = mid - up;
      }
      for (const k of [2, 1]) {
        svg.append(make('polyline', { class: `l${k}`, points: data.map((d, i) => `${x(i).toFixed(1)},${y(d[k]).toFixed(1)}`).join(' ') }),
          ...(R > 12 ? [make('text', { class: 'name', x: W - R + 6, y: ends[k - 1] + 4 }, names[k - 1])] : []));
      }
      cross = make('line', { class: 'cross', y1: T, y2: H - B, visibility: 'hidden' });
      svg.append(cross);
    }

    function show(i) {
      at = Math.max(0, Math.min(n - 1, i));
      const px = x(at);
      cross.setAttribute('x1', px); cross.setAttribute('x2', px); cross.setAttribute('visibility', 'visible');
      tip.textContent = `${data[at][0]}\n${names[0]} ${percent(data[at][1])}\n${names[1]} ${percent(data[at][2])}`;
      tip.hidden = false;
      const left = svg.offsetLeft + px, room = box.clientWidth - tip.offsetWidth - 8;
      tip.style.left = `${left + 12 > room ? Math.max(left - tip.offsetWidth - 12, 4) : left + 12}px`;
    }
    const hide = () => { tip.hidden = true; cross.setAttribute('visibility', 'hidden'); };

    svg.addEventListener('pointermove', e => {
      const r = svg.getBoundingClientRect();
      show(Math.round(((e.clientX - r.left) / r.width * W - L) / (W - L - R) * (n - 1)));
    });
    svg.addEventListener('pointerleave', hide);
    svg.addEventListener('focus', () => show(at));
    svg.addEventListener('blur', hide);
    svg.addEventListener('keydown', e => {
      const move = { ArrowLeft: -5, ArrowRight: 5, PageUp: -60, PageDown: 60 }[e.key];
      if (move) { e.preventDefault(); show(at + move); }
    });
    paint();
    new ResizeObserver(() => { if (Math.abs(svg.clientWidth - W) > 1) { hide(); paint(); } }).observe(box);
  }
  document.querySelectorAll('.chart[data-equity]').forEach(draw);
})();
