"""Compare pinned public PyTorch metadata only; never download or import wheels.

Run from the checkout with packaging 26.4 installed. All network destinations
and digests are fixed. The temporary sidecars are removed on completion.
"""

import hashlib
import sys
import tempfile
from pathlib import Path
from urllib.parse import unquote
from urllib.request import urlopen

from packaging.markers import default_environment
from packaging.metadata import Metadata
from packaging.tags import Tag, cpython_tags
from packaging.utils import canonicalize_name

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import wheelcohort

BASE = "https://download-r2.pytorch.org/whl/"
LINUX = "manylinux_2_28_x86_64.whl.metadata"
WINDOWS = "win_amd64.whl.metadata"
CASES = [
    (
        "nightly",
        "nightly/cu132/torch-2.17.0.dev20261201%2Bcu132-cp312-cp312-",
        [
            (LINUX, "e6b6e4c3bf16c0810533804dce3d754c6cd57988d9cd5c4c1041c4b0883f0605"),
            (
                WINDOWS,
                "7fb30a542f9badb5bc2024441feabd750aff1c67790d2dac629d318241914ce0",
            ),
        ],
        "different",
        [[8, 0], [0, 4]],
    ),
    (
        "stable",
        "cu132/torch-2.16.0%2Bcu132-cp312-cp312-",
        [
            (LINUX, "95dd8143283ceeb0dd17fb7d8162f0798ee68dc0523cec08ec90354a15e44692"),
            (
                WINDOWS,
                "a5836bbe1841bd635286077aeb5a4f60c502a255f1788ac00a1658c55bce1b2f",
            ),
        ],
        "consistent",
        [[0], [0]],
    ),
    (
        "cu134-abi",
        "cu134/torch-2.16.0%2Bcu134-cp314-cp314",
        [
            (
                "-" + LINUX,
                "ce5e95a7b8efd8367d40293461a52865a02a6f9b2b3a9c180bbe127013f9551b",
            ),
            (
                "t-" + LINUX,
                "aff158b6c88db12a7c6fae2997530fcce23ad484c0ce786e81d7210ac20854e3",
            ),
        ],
        "different",
        [[1, 0], [0, 0]],
    ),
    (
        "cu135-abi",
        "cu135/torch-2.16.0%2Bcu135-cp314-cp314",
        [
            (
                "-" + LINUX,
                "e42329ea56dfc72288fd5b8ec03073168fee9315b8c7235c18429076155653ed",
            ),
            (
                "t-" + LINUX,
                "4d32711c174a30fe3f3e31d76a83a2750a1f6581f58f925ed7ebe28560986759",
            ),
        ],
        "different",
        [[1, 0], [0, 0]],
    ),
]


def target(system, platform, machine, version):
    env = default_environment()
    env.update(
        platform_system=system,
        sys_platform=platform,
        platform_machine=machine,
        os_name="nt" if system == "Windows" else "posix",
        python_version=version,
        python_full_version=version + ".1",
        implementation_name="cpython",
        implementation_version=version + ".1",
        platform_python_implementation="CPython",
        platform_release="",
        platform_version="",
    )
    return env


def main():
    with tempfile.TemporaryDirectory() as tmp:
        for name, prefix, files, status, expected in CASES:
            paths = []
            for suffix, digest in files:
                url = BASE + prefix + suffix
                with urlopen(url, timeout=30) as response:
                    raw = response.read(4 * 1024 * 1024 + 1)
                if (
                    len(raw) > 4 * 1024 * 1024
                    or hashlib.sha256(raw).hexdigest() != digest
                ):
                    raise ValueError(f"metadata digest or size mismatch: {url}")
                path = Path(tmp) / name / unquote(url.rsplit("/", 1)[-1])
                path.parent.mkdir(exist_ok=True)
                path.write_bytes(raw)
                paths.append(path)
                metadata = Metadata.from_email(raw, validate=True)
                profile = wheelcohort.extract(path)[2]
                expected_requirements = {
                    wheelcohort.requirement(str(req))
                    for req in (metadata.requires_dist or [])
                }
                expected_extras = {
                    canonicalize_name(extra)
                    for extra in (metadata.provides_extra or [])
                }
                if (
                    set(profile.requires_dist) != expected_requirements
                    or set(profile.provides_extra) != expected_extras
                    or profile.requires_python != str(metadata.requires_python or "")
                ):
                    raise ValueError(f"metadata parsers disagree: {name}")
            version = "3.14" if name.endswith("abi") else "3.12"
            report = wheelcohort.compare(
                paths,
                [
                    ("linux", target("Linux", "linux", "x86_64", version)),
                    ("windows", target("Windows", "win32", "AMD64", version)),
                ],
                expected={p.name.removesuffix(".metadata") for p in paths},
            )
            deltas = [
                [len(g["requirements"]) for g in t["groups"]] for t in report["targets"]
            ]
            if report["status"] != status or deltas != expected:
                raise ValueError(
                    f"unexpected comparison: {name}: {report['status']} {deltas}"
                )
            print(name, report["status"], "target deltas:", deltas)

    # ABI compatibility is a separate question from PEP 508 marker projection.
    for abi in ("cp314", "cp314t"):
        tags = set(cpython_tags((3, 14), [abi], ["manylinux_2_28_x86_64"]))
        compatible = [
            Tag("cp314", candidate, "manylinux_2_28_x86_64") in tags
            for candidate in ("cp314", "cp314t")
        ]
        if compatible != ([True, False] if abi == "cp314" else [False, True]):
            raise ValueError(f"unexpected ABI tags: {abi}: {compatible}")
        print(abi, "compatible:", compatible)


if __name__ == "__main__":
    main()
