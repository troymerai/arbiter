"""Tracer와 GPU를 번갈아 쓰는 차례. Tracer의 tests/test_engine.py가 반대쪽을 본다."""

from __future__ import annotations

import os
import time

import pytest

from arbiter.llm import server
from arbiter.llm.turn import FRESH, Turn


def test_first_to_wait_goes_first(tmp_path):
    ours, tracer = Turn(tmp_path), Turn(tmp_path, "tracer")
    assert tracer.take() and not ours.take() and tracer.wanted()
    tracer.give()
    time.sleep(0.02)
    assert not tracer.take()  # 비켜 준 쪽이 다시 달라고 해도 먼저 기다린 쪽이 먼저다
    assert ours.take() and ours.wanted() and not tracer.wanted()
    ours.give()
    assert tracer.take() and not ours.wanted()
    tracer.give()


def test_a_dead_program_does_not_keep_others_waiting(tmp_path):
    ours, tracer = Turn(tmp_path), Turn(tmp_path, "tracer")
    assert ours.take() and not tracer.take()
    old = time.time() - FRESH - 1
    os.utime(tracer.mine, (old, old))
    assert not ours.wanted()
    ours.db.close()  # 프로그램이 죽으면 잠금이 풀린다
    assert tracer.take()
    tracer.give()


def test_model_waits_for_tracer_and_leaves_the_turn_when_there_is_no_room(tmp_path, monkeypatch):
    ours, tracer = Turn(tmp_path), Turn(tmp_path, "tracer")
    monkeypatch.setattr(server, "TURN", ours)
    monkeypatch.setattr(server, "free_vram_mib", lambda: 1000)
    assert tracer.take()
    with pytest.raises(server.GpuBusy, match="다른 프로그램"), server.running():
        pass
    assert tracer.wanted()
    tracer.give()
    with pytest.raises(server.GpuBusy, match="1000MiB"), server.running():  # 게임이나 손으로 켠 모델이 쓰고 있다
        pass
    assert tracer.take() and not tracer.wanted()
    tracer.give()
