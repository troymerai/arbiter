"""설명까지 맞았는지 채점한다. 먼저 40건을 직접 채점하고, AI 채점관이 그것과 충분히 맞을 때만 나머지를 맡긴다.

코드 채점은 결함의 유형만 본다. 유형은 맞혔는데 까닭을 틀리게 적은 답을 가려내려고 이 채점을 따로 둔다.
직접 채점은 사람이 하기로 했으나 실제로는 Claude가 했다. 누가 했는지는 agreement.json에 남긴다.
"""

from __future__ import annotations

import html
import json
import random
import subprocess
import time
from collections.abc import Iterable
from contextlib import contextmanager
from pathlib import Path
from typing import Literal

import httpx
from pydantic import BaseModel

from arbiter.agents.shapes import WEAKNESS_KO
from arbiter.quality import sets
from arbiter.quality.structures import result_tables
from arbiter.settings import load_config

QUESTION = ("이 지적이 맞는가? 그 결함이 전략과 검증 방법의 글에 정말 있고, 설명이 글의 내용과 어긋나지 않으면 맞음이다. "
            "글에 없는 일을 넘겨짚었거나, 문제가 아닌 것을 결함이라고 했거나, 까닭을 틀리게 적었으면 틀림이다. "
            "'엔진 규칙'은 에이전트가 따로 받은 설명서이니 그 말이 맞는지는 따지지 않는다.")
JUDGE = f"""너는 투자 전략 검증 답안을 채점하는 사람이다.
{QUESTION}
정답 참고는 문제를 만든 사람이 적은 것이다. 정답 참고에 없는 결함이라도 글에 정말 있으면 맞음이다.
먼저 why에 한두 문장으로 까닭을 적고, 그다음 label에 맞음 또는 틀림을 적는다. 한국어로만 쓴다."""


class Mark(BaseModel):
    why: str
    label: Literal["맞음", "틀림"]


def answer_key(set_name: str) -> dict[str, dict]:
    """문제 번호마다 에이전트가 받은 글과 결과 숫자, 그리고 정답 참고."""
    out, tables = {}, result_tables()
    for p in sets.load(set_name)["pairs"]:
        for item in sets.pair_items(set_name):
            if item.pair == p["id"]:
                key = f"결함이 있다: {WEAKNESS_KO[p['defect']]}. 해당 문장: {p['flawed']}" if item.defect else "결함이 없다."
                out[item.item_id] = {"text": f"{item.text}\n{tables.get(p['id'], '')}".rstrip(), "key": key}
    return out


def cases(rows: Iterable[dict], set_name: str, step: str = "final") -> list[dict]:
    """에이전트가 적은 지적 하나하나. 어느 구조의 답인지는 채점하는 쪽에 보이지 않게 번호로만 남긴다."""
    keys, out = answer_key(set_name), []
    for r in rows:
        for k, (weakness, evidence) in enumerate(zip(r[step]["said"], r[step]["evidence"], strict=True)):
            out.append({"case": f"{r['key']}|{step}|{k}", "item": r["item"], "agreed": weakness == r["defect"],
                        "claim": f"{WEAKNESS_KO[weakness]}. {evidence}"} | keys[r["item"]])
    return out


def pick(found: list[dict], n: int, seed: int = 40) -> list[dict]:
    """사람이 채점할 것. 유형이 맞은 것과 틀린 것을 되도록 반씩 섞고, 같은 문제는 한 번만 뽑는다."""
    rng, groups, used = random.Random(seed), {True: [], False: []}, set()
    for c in rng.sample(found, len(found)):
        groups[c["agreed"]].append(c)
    out: list[dict] = []
    for want, limit in ((False, n // 2), (True, n), (False, n)):
        for c in groups[want]:
            if len(out) < limit and c["item"] not in used:
                out.append(c)
                used.add(c["item"])
    return rng.sample(out, len(out))


def write_sheet(chosen: list[dict], path: Path) -> Path:
    """브라우저로 여는 채점지. 누른 것은 그 브라우저에 저장되고, 끝나면 파일로 내려받는다."""
    blocks = "\n".join(
        f'<section data-case="{html.escape(c["case"])}"><h2>{i + 1} / {len(chosen)}</h2>'
        f'<pre>{html.escape(c["text"])}</pre><p class="claim"><b>에이전트의 지적</b><br>{html.escape(c["claim"])}</p>'
        f'<details><summary>정답 참고 보기</summary><p>{html.escape(c["key"])}</p></details>'
        '<div class="pick"><button value="맞음">맞음</button><button value="틀림">틀림</button></div></section>'
        for i, c in enumerate(chosen))
    path.parent.mkdir(parents=True, exist_ok=True)
    page = (Path(__file__).parent / "sheet.html").read_text(encoding="utf-8")
    path.write_text(page.replace("{{question}}", QUESTION).replace("{{blocks}}", blocks)
                    .replace("{{name}}", path.stem), encoding="utf-8", newline="\n")
    return path


def human_marks(text: str, chosen: list[dict]) -> dict[str, str]:
    """사람이 채점한 것. 내려받은 파일이거나, 1번부터 O와 X로 적은 한 줄이다."""
    if text.lstrip().startswith("{"):
        return json.loads(text)
    marks = [m for m in text.upper() if m in "OX"]
    if len(marks) != len(chosen):
        raise ValueError(f"O와 X가 {len(chosen)}개여야 하는데 {len(marks)}개입니다")
    return {c["case"]: "맞음" if m == "O" else "틀림" for c, m in zip(chosen, marks, strict=True)}


def agreement(human: dict[str, str], ai: dict[str, str]) -> dict:
    """사람과 AI가 같은 답을 한 비율과 카파. 카파는 우연히 맞을 만큼을 뺀 값이다."""
    both = [k for k in human if k in ai]
    n = len(both)
    if not n:
        return {"cases": 0, "agreement": 0.0, "kappa": 0.0, "usable": False}
    same = sum(human[k] == ai[k] for k in both) / n
    chance = sum((sum(human[k] == v for k in both) / n) * (sum(ai[k] == v for k in both) / n) for v in ("맞음", "틀림"))
    kappa = 0.0 if chance == 1 else (same - chance) / (1 - chance)
    needs = load_config("judge.yaml")["needs"]
    return {"cases": n, "agreement": round(same, 3), "kappa": round(kappa, 3),
            "missed_wrong": sum(human[k] == "틀림" and ai[k] == "맞음" for k in both),
            "false_wrong": sum(human[k] == "맞음" and ai[k] == "틀림" for k in both),
            "usable": n >= needs["cases"] and same >= needs["agreement"] and kappa >= needs["kappa"]}


@contextmanager
def judge_server(wait: float = 600):
    """WSL 안의 vLLM으로 채점관을 켠다. 끝나면 끈다."""
    from openai import OpenAI

    from arbiter.llm.server import LOGS, GpuBusy, free_vram_mib

    cfg = load_config("judge.yaml")
    if (free := free_vram_mib()) < cfg["free_vram_mib"]:
        raise GpuBusy(f"GPU 메모리가 {free}MiB만 남아 있습니다(필요 {cfg['free_vram_mib']}MiB)")
    serve = (f"HF_HUB_OFFLINE=1 VLLM_NO_USAGE_STATS=1 DO_NOT_TRACK=1 exec ~/vllm/bin/vllm serve {cfg['weights']} "
             f"--served-model-name {cfg['model']} --host {cfg['host']} --port {cfg['port']} --language-model-only "
             f"--max-model-len {cfg['context']} --max-num-seqs 4 --gpu-memory-utilization 0.85")
    LOGS.mkdir(parents=True, exist_ok=True)
    with (LOGS / "judge.log").open("w", encoding="utf-8") as log:
        proc = subprocess.Popen(["wsl", "-d", cfg["wsl"], "--", "bash", "-lc", serve], stdout=log,
                                stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)
        url = f"http://{cfg['host']}:{cfg['port']}"
        try:
            end = time.monotonic() + wait
            while True:
                if proc.poll() is not None or time.monotonic() > end:
                    raise RuntimeError(f"채점관이 켜지지 않았습니다. {log.name}를 보세요")
                try:
                    if httpx.get(f"{url}/health", timeout=2).status_code == 200:
                        break
                except httpx.HTTPError:
                    pass
                time.sleep(3)
            yield OpenAI(base_url=f"{url}/v1", api_key="local", timeout=300, max_retries=1)
        finally:  # 우리가 켠 것만 끈다. 포트로 찾으므로 Tracer의 서버는 건드리지 않는다
            subprocess.run(["wsl", "-d", cfg["wsl"], "--", "pkill", "-f", f"vllm serve .*--port {cfg['port']}"], check=False)
            proc.wait(60)


def graded(path: Path) -> dict[str, str]:
    """AI 채점관이 지금까지 채점한 것."""
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    return {r["case"]: r["label"] for r in map(json.loads, lines)}


def grade(client, chosen: list[dict], path: Path) -> dict[str, str]:
    """AI 채점. 한 건씩 파일에 남기고, 이미 채점한 것은 건너뛴다."""
    cfg, have = load_config("judge.yaml"), graded(path)
    for c in chosen:
        if c["case"] in have:
            continue
        user = f"{c['text']}\n\n정답 참고: {c['key']}\n\n채점할 지적: {c['claim']}"
        out = client.chat.completions.create(
            model=cfg["model"], temperature=0.0, max_tokens=600,
            messages=[{"role": "system", "content": JUDGE}, {"role": "user", "content": user}],
            response_format={"type": "json_schema", "json_schema": {"name": "mark", "schema": Mark.model_json_schema()}})
        mark = Mark.model_validate_json(out.choices[0].message.content or "")
        have[c["case"]] = mark.label
        with path.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"case": c["case"], "label": mark.label, "why": mark.why}, ensure_ascii=False) + "\n")
    return have
