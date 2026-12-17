from __future__ import annotations

import shutil
from pathlib import Path


def keep_damaged_copy(path: Path) -> Path:
    """Copy a file that can't be read to <name>.damaged, so saving can't destroy it."""
    number = 1
    while True:
        copy = path.with_name(f"{path.name}.damaged" + (f"_{number}" if number > 1 else ""))
        if not copy.exists():
            shutil.copyfile(path, copy)
            return copy
        if copy.read_bytes() == path.read_bytes():
            return copy
        number += 1


def back_up(folder: Path, names: list[str]) -> str:
    """Rename files and folders to <name>_backup_<number>, with one number for all.

    Returns the ending that was added. If one can't be renamed, all keep their names.
    """
    present = [folder / n for n in names if (folder / n).exists()]
    number = 1
    while any(_backup_path(p, number).exists() for p in present):
        number += 1
    done: list[Path] = []
    try:
        for path in present:
            path.rename(_backup_path(path, number))
            done.append(path)
    except OSError:
        for path in done:
            _backup_path(path, number).rename(path)
        raise
    return f"_backup_{number}"


def _backup_path(path: Path, number: int) -> Path:
    return path.with_name(f"{path.stem}_backup_{number}{path.suffix}")
