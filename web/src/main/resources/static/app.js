// 위쪽 메뉴, 목록 거르기, 예시 글 넣기. 이 파일이 없어도 모든 화면을 쓸 수 있다.
(() => {
  const all = (selector) => [...document.querySelectorAll(selector)];
  const menus = all('.icons details');
  document.addEventListener('click', (e) => menus.forEach((m) => { if (!m.contains(e.target)) m.open = false; }));
  document.addEventListener('keydown', (e) => { if (e.key === 'Escape') menus.forEach((m) => { m.open = false; }); });

  all('[data-filter]').forEach((button) => button.addEventListener('click', () => {
    const want = button.dataset.filter;
    all('[data-filter]').forEach((b) => b.setAttribute('aria-pressed', b === button));
    let shown = 0;
    all('.list > a').forEach((row) => {
      row.hidden = want !== 'all' && !row.dataset.kinds.split(' ').includes(want);
      shown += !row.hidden;
    });
    const none = document.getElementById('none');
    none.textContent = button.dataset.none || '해당하는 전략이 없습니다.';
    none.hidden = shown > 0;
  }));

  all('[data-example]').forEach((button) => button.addEventListener('click', () => {
    const box = document.getElementById('text');
    box.value = button.textContent.trim();
    box.focus();
  }));
})();
