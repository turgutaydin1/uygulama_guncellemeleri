"""Programı kapatıp yeniden açmak. Dil değiştirilince kullanılır."""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from core.config import FROZEN


def command() -> list[str]:
    """Programı yeniden açacak komut."""
    if FROZEN:
        return [sys.executable]
    return [sys.executable, str(Path(sys.argv[0]).resolve())]


def start() -> None:
    """Yeni kopyayı başlatır. Bu kopya kapandıktan sonra da sürsün diye bağımsız çalışır."""
    flags = {"creationflags": 0x00000008 | 0x00000200} if sys.platform == "win32" else {"start_new_session": True}
    env = {**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"}
    subprocess.Popen(command(), close_fds=True, cwd=str(Path(command()[0]).parent), env=env, **flags)
