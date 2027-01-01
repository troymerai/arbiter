"""메모리 재기와 정리. 정리는 Windows에서만 한다.

모델 파일은 메모리에 비춰 읽으므로, 켠 직후에는 이미 GPU로 옮긴 부분까지 RAM을 차지한다.
"""

from __future__ import annotations

import ctypes
import sys
from pathlib import Path

ACCESS = 0x0400 | 0x0100  # 정보 읽기와 작업 집합 조정


class _Status(ctypes.Structure):
    _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong),
                *[(n, ctypes.c_uint64) for n in ("total", "available", "a", "b", "c", "d", "e")]]


def available_mib() -> int:
    """다른 프로그램이 바로 쓸 수 있는 RAM."""
    if sys.platform != "win32":
        line = next(x for x in Path("/proc/meminfo").read_text().splitlines() if x.startswith("MemAvailable"))
        return int(line.split()[1]) >> 10
    status = _Status()
    status.length = ctypes.sizeof(status)
    ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status))
    return status.available >> 20


def trim(pid: int) -> bool:
    """우리가 켠 프로세스가 지금 안 쓰는 RAM을 돌려주게 한다. 다시 필요한 부분은 파일에서 읽는다."""
    if sys.platform != "win32":
        return False
    kernel, psapi = ctypes.windll.kernel32, ctypes.windll.psapi
    kernel.OpenProcess.restype = ctypes.c_void_p
    kernel.CloseHandle.argtypes = psapi.EmptyWorkingSet.argtypes = [ctypes.c_void_p]
    handle = kernel.OpenProcess(ACCESS, False, pid)
    if not handle:
        return False
    try:
        return bool(psapi.EmptyWorkingSet(handle))
    finally:
        kernel.CloseHandle(handle)


class _Limits(ctypes.Structure):
    _fields_ = [("times", ctypes.c_int64 * 2), ("flags", ctypes.c_uint32), ("sets", ctypes.c_size_t * 2),
                ("active", ctypes.c_uint32), ("affinity", ctypes.c_size_t), ("priority", ctypes.c_uint32 * 2),
                ("io", ctypes.c_uint64 * 6), ("memory", ctypes.c_size_t * 4)]


def die_together(process_handle: int) -> int | None:
    """이 프로그램이 어떻게 끝나든 켜 둔 모델 서버도 함께 꺼지게 한다. 돌려준 값을 들고 있어야 유지된다."""
    if sys.platform != "win32":
        return None
    kernel = ctypes.windll.kernel32
    kernel.CreateJobObjectW.restype = ctypes.c_void_p
    kernel.SetInformationJobObject.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32]
    kernel.AssignProcessToJobObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    job = kernel.CreateJobObjectW(None, None)
    limits = _Limits(flags=0x2000)  # 작업 묶음의 마지막 손잡이가 닫히면 모두 끈다
    ok = kernel.SetInformationJobObject(job, 9, ctypes.byref(limits), ctypes.sizeof(limits))
    return job if ok and kernel.AssignProcessToJobObject(job, process_handle) else None
