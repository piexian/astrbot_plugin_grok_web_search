"""停用 v1.6.7 留下的受管 grok-search 本地副本。"""

import hashlib
import os
import stat
from contextlib import contextmanager
from pathlib import Path

from astrbot.core.resource_settings import ResourceRef, update_setting
from astrbot.core.utils.astrbot_path import get_astrbot_root

_PROOF_FILES = ("SKILL.md", "scripts/grok_search.py")


def _regular_stat(path: Path) -> os.stat_result:
    for parent in reversed(path.parents):
        if parent.is_symlink() or parent.is_junction():
            raise ValueError(f"目录是链接：{parent}")
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode):
        raise ValueError(f"不是普通文件：{path}")
    return info


@contextmanager
def _open_regular(path: Path):
    info = _regular_stat(path)
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
    with os.fdopen(os.open(path, flags | getattr(os, "O_NONBLOCK", 0)), "rb") as file:
        if not os.path.samestat(info, os.fstat(file.fileno())):
            raise OSError(f"文件在打开前已被替换：{path}")
        yield file


def _digest(path: Path) -> bytes:
    with _open_regular(path) as file:
        return hashlib.file_digest(file, "sha256").digest()


async def retire_legacy_skill(plugin_name: str) -> None:
    # 宿主的子目录 API 会解析链接，这里从根目录按原路径检查。
    root = Path(os.environ.get("ASTRBOT_ROOT") or get_astrbot_root()).absolute()
    persistent = root / "data" / "plugin_data" / plugin_name / "skill"
    marker = persistent / ".managed-files.txt"
    try:
        with _open_regular(marker) as file:
            snapshot = os.fstat(file.fileno())
            if not set(_PROOF_FILES).issubset(file.read().decode("utf-8").splitlines()):
                return
        installed = root / "data" / "skills" / "grok-search"
        for name in _PROOF_FILES:
            if _digest(persistent / name) != _digest(installed / name):
                return
    except FileNotFoundError:
        return

    ref = ResourceRef("skill", "local", None, "grok-search")
    await update_setting(ref, enabled=False)
    current = _regular_stat(marker)
    if (
        os.path.samestat(snapshot, current)
        and snapshot.st_mtime_ns == current.st_mtime_ns
    ):
        marker.unlink()
