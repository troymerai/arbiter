"""모델 서버 켜고 끄기. GPU를 다른 프로그램이 쓰고 있으면 알리고 멈춘다."""

from __future__ import annotations

import subprocess
import time
from contextlib import contextmanager

import httpx

from arbiter.llm.client import LlamaServer
from arbiter.llm.memory import die_together, trim
from arbiter.llm.turn import Turn
from arbiter.settings import DATA, LOGS, MODELS, load_config

EXE = DATA / "tools" / "llama.cpp" / "llama-server.exe"
TURN = Turn(DATA / "gpu-turn")  # Tracer도 이 폴더를 본다


class GpuBusy(RuntimeError):
    pass


def free_vram_mib() -> int:
    out = subprocess.run(["nvidia-smi", "--query-gpu=memory.free", "--format=csv,noheader,nounits"],
                         capture_output=True, text=True, check=True)
    return int(out.stdout.split()[0])


def command(name: str, cfg: dict) -> list[str]:
    model, server = cfg["models"][name], cfg["server"]
    args = [str(EXE), "-m", str(MODELS / model["file"]), "--host", server["host"], "--port", str(server["port"]),
            "-c", str(server["context"]), "-np", "1", "--jinja", "--fit-target", "512",
            "--cache-ram", str(server["cache_ram_mib"])]
    if model.get("ngram"):
        args += ["--ple", str(MODELS / model["ngram"])]
    if model.get("lora"):
        args += ["--lora", str(MODELS / model["lora"])]
    return args + model.get("extra", [])


@contextmanager
def running(name: str | None = None, wait: float = 240):
    """모델을 켜 두고 쓴다. GPU를 쓸 수 없으면 GpuBusy를 낸다. Tracer는 일을 마치는 대로 비켜 주니 조금 뒤에 다시 부른다."""
    if not TURN.take():
        raise GpuBusy("다른 프로그램이 GPU를 쓰고 있습니다. 끝나는 대로 이어서 합니다")
    try:
        with serving(name, wait) as llm:
            yield llm
    finally:
        TURN.give()


@contextmanager
def serving(name: str | None, wait: float):
    cfg = load_config("agents.yaml")
    name = name or cfg["default_model"]
    free, need = free_vram_mib(), cfg["server"]["free_vram_mib"]
    if free < need:
        raise GpuBusy(f"GPU 메모리가 {free}MiB만 남아 있습니다(필요 {need}MiB). Tracer나 게임이 켜져 있는지 보세요")
    url = f"http://{cfg['server']['host']}:{cfg['server']['port']}"
    LOGS.mkdir(parents=True, exist_ok=True)
    with (LOGS / f"llama-{name}.log").open("w", encoding="utf-8") as log:
        proc = subprocess.Popen(command(name, cfg), stdout=log, stderr=subprocess.STDOUT,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        job = die_together(int(proc._handle)) if hasattr(proc, "_handle") else None  # noqa: F841
        try:
            end = time.monotonic() + wait
            while True:
                if proc.poll() is not None:
                    raise RuntimeError(f"모델 서버가 꺼졌습니다. {log.name}를 보세요")
                try:
                    if httpx.get(f"{url}/health", timeout=2).status_code == 200:
                        break
                except httpx.HTTPError:
                    pass
                if time.monotonic() > end:
                    raise RuntimeError(f"모델 서버가 {wait}초 안에 켜지지 않았습니다. {log.name}를 보세요")
                time.sleep(1)
            llm = LlamaServer(name, f"{url}/v1")
            llm.pid = proc.pid
            trim(proc.pid)
            yield llm
        finally:
            proc.terminate()
            try:
                proc.wait(20)
            except subprocess.TimeoutExpired:
                proc.kill()
