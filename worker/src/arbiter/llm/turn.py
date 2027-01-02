"""그래픽카드 한 장을 이 PC의 Tracer와 번갈아 쓰는 차례. Tracer의 app/engine.py와 같은 약속을 따른다.

- lock을 잠근 쪽이 쓴다. 프로그램이 죽으면 잠금도 저절로 풀린다(SQLite의 잠금을 빌려 쓰고, 적는 것은 없다).
- 기다리는 쪽은 "이름.wants"에 기다리기 시작한 때를 적고 계속 새로 고친다. 먼저 기다린 쪽이 먼저 쓴다.
- 쓰는 쪽은 그 파일을 보고, 하던 일을 마치는 대로 비켜 준다.
"""

from __future__ import annotations

import sqlite3
import time
from pathlib import Path

FRESH = 90  # 이 초 동안 새로 고치지 않은 파일은 죽은 프로그램이 남긴 것으로 본다


class Turn:
    def __init__(self, folder: Path, name: str = "arbiter"):
        self.folder, self.mine = folder, folder / f"{name}.wants"
        self.since: float | None = None
        self.db: sqlite3.Connection | None = None

    def take(self) -> bool:
        """쓸 차례면 잠그고 참을 준다. 아니면 기다린다고 적어 둔다."""
        if self.db:
            return True
        self.folder.mkdir(parents=True, exist_ok=True)
        self.since = self.since or time.time()
        if any(since < self.since for since in self.others()) or not self._lock():
            self.mine.write_text(f"{self.since}", encoding="ascii")
            return False
        self.since = None
        self.mine.unlink(missing_ok=True)
        return True

    def _lock(self) -> bool:
        db = sqlite3.connect(self.folder / "lock", timeout=0, isolation_level=None, check_same_thread=False)
        try:
            db.execute("BEGIN EXCLUSIVE")
        except sqlite3.OperationalError:
            db.close()
            return False
        self.db = db
        return True

    def give(self) -> None:
        if self.db:
            self.db.close()
            self.db = None

    def others(self) -> list[float]:
        """기다리고 있는 다른 프로그램들이 기다리기 시작한 때."""
        found = []
        for path in self.folder.glob("*.wants"):
            try:
                if path != self.mine and time.time() - path.stat().st_mtime < FRESH:
                    found.append(float(path.read_text(encoding="ascii")))
            except (OSError, ValueError):
                pass  # 그사이 지웠거나 적는 중이다. 다음번에 다시 본다
        return found

    def wanted(self) -> bool:
        return bool(self.others())
