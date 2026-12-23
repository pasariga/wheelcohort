"""Stage a wheel-only Actions batch without silently overwriting collisions."""
import argparse
from pathlib import Path
from shutil import copyfile


def stage(batches: Path, dest: Path) -> int:
    dirs = sorted(batches.iterdir())
    if not dirs:
        raise ValueError("no downloaded artifact batches")
    selected = {}
    for batch in dirs:
        if batch.is_symlink() or not batch.is_dir():
            raise ValueError(f"expected an artifact directory: {batch.name!a}")
        files = sorted(batch.iterdir())
        if not files:
            raise ValueError(f"empty artifact batch: {batch.name!a}")
        for src in files:
            if src.is_symlink() or not src.is_file() or src.suffix != ".whl":
                raise ValueError(f"expected a regular wheel file: {src.name!a}")
            if src.name in selected:
                other = selected[src.name].parent.name
                raise ValueError(
                    f"duplicate wheel {src.name!a} in {other!a} and {batch.name!a}"
                )
            selected[src.name] = src
    dest.mkdir(exist_ok=False)
    for name, src in sorted(selected.items()):
        copyfile(src, dest / name)
    return len(selected)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("batches", type=Path)
    ap.add_argument("dest", type=Path)
    ns = ap.parse_args()
    try:
        n = stage(ns.batches, ns.dest)
    except (OSError, ValueError) as exc:
        ap.exit(2, f"cannot stage wheels: {str(exc)!a}\n")
    print(f"staged {n} wheel files")


if __name__ == "__main__":
    main()
