"""Cross-process file lock serializing local Aspen Plus V14 COM access."""
from __future__ import annotations

import json
import os
from pathlib import Path
import time
from typing import IO, Any


class CrossProcessFileLock:
    """Blocking/timed cross-process lock using OS file byte-locking (Windows msvcrt)."""

    def __init__(self, lock_path: Path, timeout_sec: float = 30.0, poll_sec: float = 0.2) -> None:
        self.lock_path = Path(lock_path)
        self.meta_path = Path(f"{lock_path}.meta.json")
        self.timeout_sec = timeout_sec
        self.poll_sec = poll_sec
        self._fh: IO[bytes] | None = None
        self._acquired = False

    @property
    def acquired(self) -> bool:
        return self._acquired

    def acquire(self, owner: str = "aspen-auto") -> None:
        if self._acquired:
            return
        self.lock_path.parent.mkdir(parents=True, exist_ok=True)
        fh = open(self.lock_path, "a+b")
        # Ensure at least 1 byte exists for msvcrt.locking
        fh.seek(0, os.SEEK_END)
        if fh.tell() == 0:
            fh.write(b"\x00")
            fh.flush()

        deadline = time.perf_counter() + self.timeout_sec
        while True:
            try:
                fh.seek(0)
                if os.name == "nt":
                    import msvcrt

                    msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                self._fh = fh
                self._acquired = True
                try:
                    self.meta_path.write_text(
                        json.dumps(
                            {"pid": os.getpid(), "owner": owner, "acquired_at": time.time()},
                            indent=2,
                        ),
                        encoding="utf-8",
                    )
                except OSError:
                    pass
                return
            except OSError:
                if time.perf_counter() >= deadline:
                    fh.close()
                    holder = self.read_holder_info()
                    raise TimeoutError(
                        f"Timed out after {self.timeout_sec}s waiting for Aspen COM lock {self.lock_path}. "
                        f"Current holder: {holder}"
                    )
                time.sleep(self.poll_sec)

    def release(self) -> None:
        if not self._acquired or self._fh is None:
            return
        try:
            self._fh.seek(0)
            if os.name == "nt":
                import msvcrt

                msvcrt.locking(self._fh.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl

                fcntl.flock(self._fh.fileno(), fcntl.LOCK_UN)
        except OSError:
            pass
        finally:
            try:
                self._fh.close()
            except OSError:
                pass
            self._fh = None
            self._acquired = False
            try:
                if self.meta_path.exists():
                    self.meta_path.unlink()
            except OSError:
                pass

    def read_holder_info(self) -> dict[str, Any] | None:
        try:
            if self.meta_path.exists():
                return json.loads(self.meta_path.read_text(encoding="utf-8"))
        except Exception:
            return None
        return None

    def __enter__(self) -> "CrossProcessFileLock":
        self.acquire()
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.release()
