"""Fetch four pinned public metadata files; not part of wheelcohort's runtime."""

import argparse
import hashlib
import json
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import urlopen

SAMPLES = {
    ("tensorflow-cpu", "2.19.0"): {
        "tensorflow_cpu-2.19.0-cp312-cp312-manylinux_2_17_x86_64.manylinux2014_x86_64.whl": "7ea1aef732ac634bc467be5a352182111b4781c8158d3f7d59d58ccb44e5ab6a",
        "tensorflow_cpu-2.19.0-cp312-cp312-win_amd64.whl": "245c4965c1b54df163d8e7520eade8c297d64565fe36179b6de9ac6d28fe9629",
    },
    ("markupsafe", "3.0.2"): {
        "MarkupSafe-3.0.2-cp312-cp312-manylinux_2_17_x86_64.manylinux2014_x86_64.whl": "680c1b6614a65dd7c5b8c33eac41e97a21d1901386112c952c922ec331cffa7c",
        "MarkupSafe-3.0.2-cp312-cp312-win_amd64.whl": "9e1a1a6e3ba9046e358ff2713c2277ca582b67a171f2830215b88b17d29a7ea7",
    },
}


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("output", type=Path, help="new directory to create")
    dest = ap.parse_args().output
    dest.mkdir(exist_ok=False)
    for (project, version), sample in SAMPLES.items():
        with urlopen(
            f"https://pypi.org/pypi/{project}/{version}/json", timeout=30
        ) as r:
            release = json.load(r)
        urls = {row["filename"]: row["url"] for row in release["urls"]}
        folder = dest / project
        folder.mkdir()
        for filename, expected in sample.items():
            url = urls[filename] + ".metadata"
            where = urlsplit(url)
            if where.scheme != "https" or where.netloc != "files.pythonhosted.org":
                raise ValueError(f"unexpected origin for {filename}")
            with urlopen(url, timeout=30) as r:
                raw = r.read(4 * 1024 * 1024 + 1)
            if hashlib.sha256(raw).hexdigest() != expected:
                raise ValueError(f"sidecar digest changed: {filename}")
            path = folder / (filename + ".metadata")
            with path.open("xb") as stream:
                stream.write(raw)
            print(path)


if __name__ == "__main__":
    main()
