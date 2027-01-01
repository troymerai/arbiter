// 전략을 하나씩 골라 검증을 맡기는 화면. 고른 답을 전략 명세(strategy-spec.v1)로 바꿔 서버에 보낸다.
// 서버가 이름, 계열, 날짜를 다시 채우고 명세를 검사한다. 글로 적는 화면은 서버가 그린 것을 그대로 쓴다.
(() => {
  const { $, $$, esc, draft } = ui, pick = $('#pick'), write = $('#write');
  if (!pick) return;

  /* ---- 그림 ---- */
  const pic=p=>`<svg class="pic" viewBox="0 0 96 48" fill="none" stroke-width="5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${p}</svg>`;
  const P=(d,c)=>`<path d="${d}" stroke="${c}"/>`,B=(x,h,c,w=16)=>`<rect x="${x}" y="${46-h}" width="${w}" height="${h}" rx="4" fill="${c}"/>`,G='var(--cmp)',M='var(--brand)';
  const dots=(n,c=10,all=n)=>{const r=Math.ceil(all/c),s=Math.min(96/c,48/r),o=[];for(let i=0;i<all;i++)o.push(`<circle cx="${(i%c+.5)*s}" cy="${((i/c|0)+.5)*s}" r="${s*.34}" fill="${i<n?M:'var(--dim)'}"/>`);return pic(o.join(''))};
  const N = { 5: '1주', 20: '1개월', 60: '3개월', 120: '6개월', 250: '1년' };

  /* ---- 고를 수 있는 것 ---- */
  const UNI=[['stock300','큰 회사 주식 300개','코스피와 코스닥에서 규모가 큰 순서예요.',dots(75,15)],['stock100','아주 큰 회사 주식 100개','삼성전자, 현대차처럼 규모가 가장 큰 회사들이에요.',dots(25,15,75)],['etf','국내 상장 ETF 100개','ETF는 여러 주식을 한 바구니에 담은 상품이에요. 2배로 움직이거나 거꾸로 움직이는 것은 빼요.',pic(`<path d="M14 18h68l-7 26H21z" fill="${M}"/><path d="M30 18l10-14M66 18L56 4" stroke="${M}"/>`)],['sector','업종별 대표 ETF','반도체, 은행, 자동차처럼 업종마다 가장 큰 ETF를 하나씩만 봐요.',pic([0,1,2,3,4,5].map(i=>`<rect x="${4+i%3*31}" y="${2+(i/3|0)*23}" width="26" height="19" rx="5" fill="${i%2?G:M}"/>`).join(''))]];
  /* 기준: 키, 이름, 설명, 그림, 규칙(kind, order), 고를 기간, 문장 */
  const BY=[['up','최근 많이 오른 것','오르던 흐름이 이어진다고 보는 방법이에요.',pic(P('M6 42L30 30L46 34L88 8','var(--up)')),'return','high',[20,60,120,250],n=>`최근 ${n} 동안 가장 많이 오른`],
   ['down','최근 많이 내린 것','너무 내렸으면 다시 오른다고 보는 방법이에요.',pic(P('M6 8L30 20L46 16L88 42','var(--down)')),'return','low',[5,20,60,120],n=>`최근 ${n} 동안 가장 많이 내린`],
   ['calm','가격이 덜 흔들리는 것','하루하루 오르내림이 작은 쪽을 골라요.',pic(P('M6 40L20 6L36 42L52 6L68 42L88 8','var(--dim)')+P('M6 26L22 22L38 27L54 21L70 26L88 22',M)),'volatility','low',[20,60,120,250],n=>`최근 ${n} 동안 가격이 가장 덜 흔들린`],
   ['pe','버는 돈에 비해 싼 회사','1년 이익에 비해 주가가 낮은 회사예요. PER이 낮다고도 해요.',pic(B(22,20,G,20)+B(54,44,M,20)),'earnings_yield','high',0,()=>'1년 이익에 비해 주가가 가장 싼'],
   ['pb','가진 재산에 비해 싼 회사','빚을 뺀 재산에 비해 주가가 낮은 회사예요. PBR이 낮다고도 해요.',pic(`<path d="M14 44V22L32 8l18 14v22z" fill="${M}"/>`+B(64,16,G,18)),'book_to_price','high',0,()=>'가진 재산에 비해 주가가 가장 싼'],
   ['grow','이익이 늘어난 회사','1년 전 같은 때보다 영업이익이 많이 늘어난 회사예요.',pic(B(10,14,G,18)+B(36,26,G,18)+B(62,42,M,18)),'earnings_growth','high',0,()=>'1년 전보다 이익이 가장 많이 늘어난'],
   ['roe','돈을 잘 버는 회사','가진 돈에 비해 이익이 큰 회사예요. ROE가 높다고도 해요.',pic(`<circle cx="26" cy="24" r="18" fill="${M}"/><path d="M19 25l5 5 9-11" stroke="var(--on)" stroke-width="4"/>`+B(56,26,G,12)+B(74,40,M,12)),'roe','high',0,()=>'가진 돈에 비해 이익이 가장 큰'],
   ['fr','외국인이 많이 산 주식','회사 규모에 비해 외국인이 많이 산 주식이에요.',pic(`<circle cx="24" cy="24" r="19" stroke="${M}" stroke-width="4"/><path d="M5 24h38M24 5c-10 11-10 27 0 38M24 5c10 11 10 27 0 38" stroke="${M}" stroke-width="3"/>`+P('M62 34V12M54 20l8-8 8 8','var(--up)')),'foreign_buying','high',[5,20,60,120],n=>`최근 ${n} 동안 외국인이 가장 많이 산`],
   ['in','기관이 많이 산 주식','회사 규모에 비해 은행, 보험사, 연기금이 많이 산 주식이에요.',pic(`<path d="M6 20L26 6l20 14z" fill="${M}"/>`+P('M12 26v12M26 26v12M40 26v12M6 44h40',M)+P('M70 34V12M62 20l8-8 8 8','var(--up)')),'institution_buying','high',[5,20,60,120],n=>`최근 ${n} 동안 기관이 가장 많이 산`]];
  const stock = (w) => w.u.startsWith('stock'), by = (w) => BY.find((x) => x[0] === w.b), U = (w) => UNI.find((x) => x[0] === w.u);
  const unit = (w) => stock(w) ? '주식' : 'ETF', ea = (n) => 100 / n >= 10 || Number.isInteger(100 / n) ? +(100 / n).toFixed(1) : (100 / n).toFixed(1);
  /* 질문 순서. 앞의 답에 따라 기간 질문은 없을 수 있다 */
  const ASK=[['u','어떤 상품 중에서 고를까요?','여기서 후보를 정하고, 다음 질문에서 고르는 기준을 정해요.',()=>UNI],
   ['b','무엇을 보고 고를까요?','고른 기준으로 순위를 매기고, 1등부터 차례로 사요.',w=>BY.slice(0,stock(w)?9:3).map(x=>stock(w)?x:[x[0],x[1],x[2],x[3]])],
   ['n','얼마 동안의 기록을 볼까요?','기간이 길수록 잠깐 오르내린 영향이 작아져요.',w=>by(w)[6].map((n,i)=>[n,`최근 ${N[n]}`,`주식시장이 열린 날로 ${n}일이에요.`,pic(`<rect x="4" y="20" width="88" height="10" rx="5" fill="var(--dim)"/><rect x="${92-[14,32,56,88][i]}" y="20" width="${[14,32,56,88][i]}" height="10" rx="5" fill="${M}"/>`)]),w=>!!by(w)?.[6]],
   ['c','몇 개를 살까요?','모두 같은 금액으로 나눠 사요.',w=>(stock(w)?[10,20,30,50]:w.u==='etf'?[3,5,10,20]:[2,3,5,10]).map((n,i,a)=>[n,n+'개',`하나에 전체 돈의 ${ea(n)}%씩 넣어요.${i?'':' 하나가 크게 떨어지면 영향이 커요.'}`,dots(n,a[3]>20?10:a[3]>10?10:5,a[3])])],
   ['r','얼마나 자주 바꿀까요?','순위를 다시 매겨서, 밀려난 것은 팔고 새로 올라온 것을 사요.',()=>[['monthly','한 달에 한 번','매달 마지막 거래일에 순위를 다시 매겨요.',pic([0,1,2,3].map(i=>`<rect x="${2+i*24}" y="12" width="18" height="24" rx="5" fill="${i===3?M:'var(--dim)'}"/>`).join(''))],['weekly','일주일에 한 번','매주 마지막 거래일에 순위를 다시 매겨요. 더 자주 사고팔아서 비용도 더 들어요.',pic([0,1,2,3].map(i=>`<rect x="${2+i*24}" y="12" width="18" height="24" rx="5" fill="${M}"/>`).join(''))]]]];
  const asks = (w) => ASK.filter((a) => !a[4] || a[4](w) || !w.b);
  const SHORT = { u: '어떤 상품 중에서', b: '무엇을 보고', n: '얼마 동안', c: '몇 개를', r: '얼마나 자주' };

  /* ---- 고른 것을 말과 명세로 ---- */
  const say = (w) => `${U(w)[1]} 중에서, ${by(w)[7](N[w.n])} ${w.c}개를 골라 ${w.r === 'monthly' ? '매달' : '매주'} 바꿔요.`;
  const named = (w) => `${by(w)[1].replace(/ (것|회사|주식)$/, '')} ${unit(w)} ${w.c}개`;
  const label = (w, k) => k === 'u' ? U(w)?.[1] : k === 'b' ? by(w)?.[1] : k === 'n' ? w.n && `최근 ${N[w.n]}` : k === 'c' ? w.c && `${w.c}개` : w.r && (w.r === 'monthly' ? '한 달에 한 번' : '일주일에 한 번');
  const spec = (w) => ({
    spec_version: '1', name: w.name, family: 'none', source: 'human', original_text: say(w),
    universe: { kind: { etf: 'kr_etf', sector: 'kr_sector_etf' }[w.u] || 'kr_stock_top_cap', count: { stock300: 300, stock100: 100, etf: 100, sector: 30 }[w.u], reconstitution: 'yearly_first_trading_day' },
    rule: { type: 'rank', by: { kind: by(w)[4], n: by(w)[6] ? w.n : null, skip: 0 }, order: by(w)[5], top_n: w.c, rebalance: w.r, filters: [] },
    rule_fixed_on: new Date().toLocaleDateString('sv-SE', { timeZone: 'Asia/Seoul' }), tuned_on_past_results: w.tuned === 'true',
  });

  /* ---- 화면 ---- */
  /* 작성하던 것을 되살린다. 지금도 고를 수 있는 답만 쓴다 */
  function revive(was) {
    const w = { i: 0 };
    for (const [k, , , opts, has] of ASK) {
      if (k !== 'u' && !w.u) break;
      if ((!has || has(w)) && opts(w).some((o) => o[0] === was[k])) w[k] = was[k];
    }
    const A = asks(w), gap = A.findIndex((x) => w[x[0]] == null);
    w.i = Math.min(Math.max(0, was.i | 0), gap < 0 ? A.length : gap);
    if (was.back) w.back = 1;
    if (typeof was.name === 'string') w.name = was.name.slice(0, 60);
    if (/^(true|false)$/.test(was.tuned)) w.tuned = was.tuned;
    return w;
  }
  const saved = draft.get(), again = $('#again');
  let wz = revive(saved.wz || {});
  again.hidden = draft.returned || !wz.u && saved.text == null;
  const keep = (at) => { again.hidden = true; draft.put({ wz: wz.u ? wz : undefined, ...at && { mode: at } }); };

  function mode(at, focus) {
    pick.hidden = at !== 'pick'; write.hidden = at === 'pick';
    $$('[data-mode]').forEach((b) => b.setAttribute('aria-pressed', b.dataset.mode === at));
    if (focus) ($('h1', at === 'pick' ? pick : write))?.focus({ preventScroll: true });
  }

  function draw(focus) {
    const w = wz, A = asks(w), n = A.length;
    if (w.i >= n) last(w, A); else question(w, A);
    if (focus) { $('h1', pick).focus({ preventScroll: true }); scrollTo(0, 0); }
  }

  function question(w, A) {
    const a = A[w.i], opts = a[3](w);
    ui.fill(pick, `<section class="card c8 wq"><div class="top"><p class="prog" role="img" aria-label="질문 ${A.length}개 중 ${w.i + 1}번째">${A.map((_, i) => `<i class="${i <= w.i ? 'f' : ''}"></i>`).join('')}</p>${$('#s-modes').innerHTML}</div>
      ${w.i ? '<button type="button" class="back" data-back>‹ 이전</button>' : ''}<h1 tabindex="-1">${a[1]}</h1><p class="lead">${a[2]}</p>
      <div class="opts n${opts.length}">${opts.map((o) => `<button type="button" data-opt="${o[0]}" aria-pressed="${String(w[a[0]]) === String(o[0])}">${o[3]}<span><b>${o[1]}</b><small>${o[2]}</small></span></button>`).join('')}</div></section>
      <section class="card c4 w mine"><h2>${w.i ? '지금까지 고른 내용이에요' : '고른 내용이 여기에 쌓여요'}</h2><ol class="steps">${A.map((x, i) => {
        const v = i < w.i || w[x[0]] != null ? label(w, x[0]) : '';
        return `<li class="${i === w.i ? 'now' : ''}"><i>${i + 1}</i><p><span>${SHORT[x[0]]}</span>${v ? `<b>${v}</b>` : `<b class="sub">${i === w.i ? '고르는 중' : '아직 안 골랐어요'}</b>`}</p></li>`;
      }).join('')}</ol><p class="sub note">더 자세한 조건이 있으면 '직접 적기'에서 말로 적어도 돼요.</p></section>`);
    $$('[data-mode]', pick).forEach((b) => b.setAttribute('aria-pressed', b.dataset.mode === 'pick'));
  }

  function last(w, A) {
    w.name ??= named(w);
    ui.fill(pick, `<section class="card c7"><button type="button" class="back" data-back>‹ 이전</button><h2 class="sub plain">이렇게 이해했어요</h2><h1 tabindex="-1" class="gap-t">${say(w)}</h1>
      <ul class="rows plain fill gap-m">${A.map((a, i) => `<li><span class="sub">${SHORT[a[0]]}</span><span class="r"><b>${label(w, a[0])}</b><button type="button" class="edit" data-step="${i}" aria-label="${SHORT[a[0]]} 바꾸기">바꾸기</button></span></li>`).join('')}</ul></section>
      <div class="col c5 w">${$('#s-same').innerHTML}<section class="card"><h2>맡기기 전에 2가지만 알려 주세요</h2></section></div>`);
    const form = $('#s-last').content.cloneNode(true).firstElementChild;
    $('section:last-child', $('.col', pick)).append(form);
    form.elements.name.value = w.name;
    if (w.tuned) form.elements.tuned.value = w.tuned;
    const check = () => {
      w.name = form.elements.name.value; w.tuned = form.elements.tuned.value || undefined;
      $('.why-tuned', form).textContent = w.tuned === 'true' ? '과거에 맞춘 규칙일 수 있어서, 결과가 좋아도 보류까지만 받을 수 있어요.' : '차트나 수익률을 보면서 조건을 고쳤다면 "네"를 골라 주세요.';
      $('.btn', form).disabled = !w.tuned || !w.name.trim();
    };
    form.addEventListener('input', () => { check(); keep(); });
    form.addEventListener('submit', () => {
      w.name = w.name.trim();
      form.elements.spec.value = JSON.stringify(spec(w));
      keep();
      draft.sent();
      $('.btn', form).disabled = true;
    });
    check();
  }

  function choose(v) {
    const w = wz, a = asks(w)[w.i], k = a[0];
    v = +v || v;
    if (k === 'u' && w.u && w.u !== v) {                 // 상품이 바뀌면 그 상품에 없는 답을 지운다
      const was = stock(w), before = w.u;
      w.u = v;
      if (was !== stock(w)) {
        if (w.b && !['up', 'down', 'calm'].includes(w.b)) { delete w.b; delete w.n; }
        delete w.c;
      } else if (before !== v && !was) delete w.c;
    }
    if (k === 'b' && w.b !== v) delete w.n;
    w[k] = v;
    delete w.name;
    const A = asks(w);
    w.i = w.back ? A.findIndex((x) => w[x[0]] == null) : w.i + 1;   // 하나만 고치러 왔으면 빈 답이 있는 곳으로, 없으면 마지막으로
    if (w.i < 0) w.i = A.length;
    if (w.i >= A.length) w.back = 0;
    keep();
    $$('.opts button', pick).forEach((b) => b.setAttribute('aria-pressed', b.dataset.opt === String(v)));
    setTimeout(() => draw(true), matchMedia('(prefers-reduced-motion:reduce)').matches ? 0 : 160);
  }

  document.addEventListener('click', (e) => {
    const b = e.target.closest('button'), d = b?.dataset;
    if (!b) return;
    if (d.mode) { mode(d.mode, true); keep(d.mode); }
    else if (d.opt) choose(d.opt);
    else if (d.step) { wz.i = +d.step; wz.back = 1; draw(true); } else if ('back' in d) { wz.i -= 1; wz.back = 0; draw(true); } else if ('fresh' in d) {
      const box = $('#text');
      box.value = box.defaultValue;
      box.dispatchEvent(new Event('input'));
      wz = { i: 0 };
      draft.drop();
      again.hidden = true;
      draw(true);
      mode(pick.dataset.start, true);
    }
  });
  draw();
  mode(!draft.returned && saved.mode || pick.dataset.start);
  if ($('#s-json').content.querySelector('textarea').value) $('[data-sheet=json]').click();   // 명세가 틀려 돌아왔으면 그 창을 다시 연다
})();

/* 글로 적기: 글자 수를 세고, 예시를 누르면 넣어 준다. 적는 동안 저장한다 */
(() => {
  const { $, draft } = ui, box = $('#text'), count = $('#count'), go = $('#go');
  if (!box) return;
  const show = () => { count.textContent = `${box.value.length} / 1000자`; go.disabled = !box.value.trim(); };
  const keep = () => {
    const again = $('#again');
    if (again) again.hidden = true;
    draft.put({ text: box.value === box.defaultValue ? undefined : box.value, mode: 'write' });
  };
  if (!draft.returned) box.value = draft.get().text ?? box.value;
  box.addEventListener('input', () => { show(); keep(); });
  box.form.addEventListener('submit', draft.sent);
  document.addEventListener('click', (e) => {
    const b = e.target.closest('[data-example]');
    if (!b) return;
    box.value = b.textContent.trim();
    show();
    keep();
    box.focus({ preventScroll: true });
    go.scrollIntoView({ block: 'nearest' });
  });
  show();
})();
