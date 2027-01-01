// 진행 중인 일이 있으면 화면을 새로 읽는다. 글을 쓰는 동안에는 지워지지 않게 기다린다.
(() => {
  const seconds = Number(document.currentScript.dataset.seconds);
  const writing = () => [...document.querySelectorAll('textarea, input:not([type=hidden]):not([type=radio])')]
    .some((x) => x === document.activeElement || x.value !== x.defaultValue);
  setInterval(() => { if (!writing()) location.reload(); }, seconds * 1000);
})();
