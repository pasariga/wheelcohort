"""Offline comparison of the dependency metadata of sibling wheels."""

from __future__ import annotations

import argparse
import json
import lzma
import sys
import zipfile
import zlib
from collections import defaultdict
from dataclasses import dataclass
from email import policy
from email.parser import HeaderParser
from pathlib import Path

from packaging.markers import default_environment
from packaging.requirements import Requirement
from packaging.specifiers import SpecifierSet
from packaging.utils import canonicalize_name as canonical
from packaging.utils import parse_wheel_filename
from packaging.version import Version

LIMIT = 4 * 1024 * 1024
ENV_KEYS = frozenset(default_environment())
FIELDS = ("requires_python", "provides_extra", "requires_dist")


class InputError(ValueError):
    pass


def limited(stream):
    data = stream.read(LIMIT + 1)
    if len(data) > LIMIT:
        raise InputError("metadata exceeds 4 MiB")
    return data


def get_payload(path, name, release):
    if path.name.endswith(".whl.metadata"):
        with path.open("rb") as stream:
            return limited(stream)
    with zipfile.ZipFile(path) as zf:
        items = [
            e
            for e in zf.infolist()
            if e.filename.count("/") == 1 and e.filename.endswith(".dist-info/METADATA")
        ]
        if len(items) != 1:
            raise InputError(
                f"expected one root .dist-info/METADATA, found {len(items)}"
            )
        item = items[0]
        stem = item.filename[: -len(".dist-info/METADATA")]
        parts = stem.rsplit("-", 1)
        if (
            len(parts) != 2
            or canonical(parts[0], validate=True) != name
            or Version(parts[1]) != release
        ):
            raise InputError(".dist-info directory disagrees with filename")
        if item.file_size > LIMIT:
            raise InputError("metadata exceeds 4 MiB")
        with zf.open(item) as stream:
            return limited(stream)


def requirement(value):
    try:
        req = Requirement(value)
    except SyntaxError as err:
        # Older packaging versions can leak SyntaxError for malformed escapes.
        raise InputError("invalid requirement marker") from err
    preserve_marker = False
    if req.marker is not None:
        if req.url is None:
            marker_text = value.partition(";")[2]
        else:
            tail = value.partition("@")[2].lstrip()
            if not tail.startswith(req.url):
                raise InputError("cannot isolate environment marker")
            marker_text = tail[len(req.url):].lstrip()
            if not marker_text.startswith(";"):
                raise InputError("cannot isolate environment marker")
            marker_text = marker_text[1:]
        if chr(92) in marker_text:
            raise InputError("backslash escapes in environment markers are unsupported")
        # Older packaging versions can serialize a double quote inside a
        # single-quoted value as a different marker expression.
        quote = None
        for char in marker_text:
            if char not in ("'", '"'):
                continue
            if quote is None:
                quote = char
            elif char == quote:
                quote = None
            elif quote == "'":
                preserve_marker = True
    req.name = canonical(req.name, validate=True)
    req.extras = {canonical(x, validate=True) for x in req.extras}
    if preserve_marker:
        # Keep the validated marker spelling instead of an unsafe serialization.
        req.marker = None
        return f"{req} ; {marker_text.strip()}"
    return str(req)


@dataclass(frozen=True)
class Profile:
    requires_python: str
    provides_extra: tuple[str, ...]
    requires_dist: tuple[str, ...]


def extract(path):
    fname = path.name.removesuffix(".metadata")
    name, release, _, _ = parse_wheel_filename(fname)
    raw = get_payload(path, name, release)
    header = HeaderParser(policy=policy.default).parsestr(raw.decode("utf-8"))
    if header.defects:
        raise InputError(
            f"malformed metadata header: {header.defects[0].__class__.__name__}"
        )

    def single(key, *, required=False):
        values = header.get_all(key, [])
        if (
            len(values) > 1
            or (required and not values)
            or (values and not values[0].strip())
        ):
            raise InputError(f"missing or repeated {key}")
        return values[0].strip() if values else ""

    meta_version = single("Metadata-Version", required=True)
    if meta_version not in {"1.2", "2.1", "2.2", "2.3", "2.4", "2.5", "2.6"}:
        raise InputError(f"unsupported Metadata-Version: {meta_version}")
    if canonical(single("Name", required=True), validate=True) != name:
        raise InputError("metadata Name disagrees with wheel filename")
    if Version(single("Version", required=True)) != release:
        raise InputError("metadata Version disagrees with wheel filename")
    requires_python = single("Requires-Python")
    extras = {
        canonical(s.strip(), validate=True)
        for s in header.get_all("Provides-Extra", [])
    }
    reqs = {requirement(s.strip()) for s in header.get_all("Requires-Dist", [])}
    return (
        fname,
        (name, release),
        Profile(
            str(SpecifierSet(requires_python)),
            tuple(sorted(extras)),
            tuple(sorted(reqs)),
        ),
    )


def flatten(paths):
    out = []
    for path in paths:
        if path.is_dir():
            children = sorted(
                p for p in path.iterdir() if p.name.endswith((".whl", ".whl.metadata"))
            )
            if not children:
                raise InputError(f"{path.name}: no wheels or sidecars in directory")
            out.extend(children)
        else:
            out.append(path)
    return sorted(out, key=lambda p: p.name)


def for_target(profile, env, extra):
    supported = not profile.requires_python or SpecifierSet(
        profile.requires_python
    ).contains(env["python_full_version"], prereleases=True)
    if not supported:
        return {"supports_python": False, "provides_extra": None, "requirements": []}
    offers_extra = extra in profile.provides_extra if extra else None
    active = set()
    for item in profile.requires_dist:
        req = Requirement(item)
        # Installing a requested extra adds its dependencies to the base set.
        if req.marker is None or any(
            req.marker.evaluate(dict(env, extra=x))
            for x in ({"", extra} if offers_extra else {""})
        ):
            req.marker = None
            active.add(str(req))
    return {
        "supports_python": True,
        "provides_extra": offers_extra,
        "requirements": sorted(active),
    }


def compare(paths, targets=(), extra="", expected=None):
    grouped = defaultdict(list)
    release = None
    seen = set()
    for path in flatten(paths):
        try:
            fname, identity, profile = extract(path)
        except (
            ValueError,
            OSError,
            zipfile.BadZipFile,
            RuntimeError,
            LookupError,
            EOFError,
            zlib.error,
            lzma.LZMAError,
            NotImplementedError,
        ) as err:
            raise InputError(f"{path.name}: {err}") from err
        if fname in seen:
            raise InputError(f"repeated artifact identity: {fname}")
        if release is not None and release != identity:
            raise InputError("mixed projects or versions; supply exactly one release")
        seen.add(fname)
        grouped[profile].append(fname)
        release = identity
    if expected is not None and seen != expected:
        raise InputError(
            "inventory mismatch; missing="
            + repr(sorted(expected - seen))
            + "; unexpected="
            + repr(sorted(seen - expected))
        )
    if len(seen) < 2:
        raise InputError("need at least two distinct wheel artifacts from one release")
    ordered = sorted(grouped, key=lambda p: min(grouped[p]))
    groups = [
        {"id": i + 1, "artifacts": sorted(grouped[p])} for i, p in enumerate(ordered)
    ]
    differences = {}
    for field in FIELDS:
        vals = [getattr(p, field) for p in ordered]
        if len(set(vals)) <= 1:
            continue
        if field == "requires_python":
            differences[field] = list(vals)
        else:
            common = set.intersection(*(set(v) for v in vals))
            differences[field] = [sorted(set(v) - common) for v in vals]
    projections = []
    for name, env in targets:
        vals = [for_target(p, env, extra) for p in ordered]
        sets = [set(v["requirements"]) for v in vals]
        common = set.intersection(*sets)
        differs = any(v != vals[0] for v in vals)
        projections.append(
            {
                "target": name,
                "extra": extra or None,
                "different": differs,
                "groups": [
                    dict(v, requirements=sorted(s - common)) for v, s in zip(vals, sets)
                ],
            }
        )
    return {
        "schema": 1,
        "project": release[0],
        "version": str(release[1]),
        "status": "consistent" if len(ordered) == 1 else "different",
        "groups": groups,
        "differences": differences,
        "targets": projections,
    }


def inventory(path):
    with path.open("rb") as stream:
        names = json.loads(limited(stream))
    if not isinstance(names, list) or any(not isinstance(n, str) for n in names):
        raise InputError(f"{path.name}: expected a JSON array of wheel filenames")
    for name in names:
        if Path(name).name != name or "/" in name or chr(92) in name:
            raise InputError(f"{path.name}: expected basenames, not paths")
        parse_wheel_filename(name)
    if len(set(names)) != len(names):
        raise InputError(f"{path.name}: duplicate inventory entries")
    return set(names)


def target(path):
    with path.open("rb") as stream:
        data = json.loads(limited(stream))
    if (
        not isinstance(data, dict)
        or set(data) != ENV_KEYS
        or not all(isinstance(v, str) for v in data.values())
    ):
        raise InputError(
            f"{path.name}: expected full PEP 508 environment; see --print-environment"
        )
    version = Version(data["python_full_version"])
    if len(version.release) < 2 or data["python_version"] != ".".join(
        map(str, version.release[:2])
    ):
        raise InputError(
            f"{path.name}: python_version disagrees with python_full_version"
        )
    return path.name, data


def text_report(report):
    print(
        f"{report['project']} {report['version']}: {report['status']} ({len(report['groups'])} profiles)"
    )
    for g in report["groups"]:
        print(f"  [{g['id']}] " + ", ".join(ascii(n) for n in g["artifacts"]))
    for field, values in report["differences"].items():
        print(field + " (common values omitted):")
        for i, v in enumerate(values, 1):
            print(f"  [{i}] " + json.dumps(v, ensure_ascii=True))
    for p in report["targets"]:
        result = "different" if p["different"] else "same projection"
        print(f"{p['target']!a} (extra={p['extra'] or '<base>'}): {result}")
        if p["different"]:
            for i, v in enumerate(p["groups"], 1):
                print(f"  [{i}] " + json.dumps(v, sort_keys=True))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument(
        "inputs",
        nargs="*",
        type=Path,
        help="wheel, .whl.metadata sidecar or flat wheel directory",
    )
    ap.add_argument(
        "--json", action="store_true", help="emit a machine-readable report"
    )
    ap.add_argument(
        "--target",
        action="append",
        default=[],
        type=Path,
        help="explicit marker environment JSON (repeatable)",
    )
    ap.add_argument(
        "--expect",
        type=Path,
        help="expected release inventory: a JSON array of .whl basenames",
    )
    ap.add_argument(
        "--extra", help="also project this extra in all target environments"
    )
    ap.add_argument(
        "--print-environment",
        action="store_true",
        help="print this interpreter's full marker environment",
    )
    ns = ap.parse_args(argv)
    if ns.print_environment:
        if ns.inputs or ns.target or ns.extra or ns.json or ns.expect:
            ap.error("--print-environment takes no other arguments")
        print(json.dumps(default_environment(), sort_keys=True, indent=2))
        return 0
    try:
        if ns.extra and not ns.target:
            raise InputError("--extra requires --target")
        envs = [target(p) for p in ns.target]
        if len({name for name, _ in envs}) != len(envs):
            raise InputError("duplicate target filename")
        report = compare(
            ns.inputs,
            envs,
            canonical(ns.extra, validate=True) if ns.extra else "",
            inventory(ns.expect) if ns.expect else None,
        )
    except (
        InputError,
        OSError,
        ValueError,
        LookupError,
        RuntimeError,
        NotImplementedError,
    ) as err:
        if ns.json:
            print(json.dumps({"schema": 1, "status": "incomplete", "error": str(err)}))
        else:
            print(f"incomplete: {str(err)!a}", file=sys.stderr)
        return 2
    if ns.json:
        print(json.dumps(report, indent=2, sort_keys=True))
    else:
        text_report(report)
    return int(report["status"] == "different")


if __name__ == "__main__":
    sys.exit(main())
