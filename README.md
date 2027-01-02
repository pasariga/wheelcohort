# wheelcohort

Catch dependency drift between platform wheels **before you publish**. Give
wheelcohort the wheels from one release; it groups identical declaration
profiles and shows which dependency, Python constraint or extra separates
them. It doesn't import your package, resolve dependencies or need a network
connection to run.

Why this matters: [uv's universal resolver](https://docs.astral.sh/uv/reference/internals/resolver/)
expects the wheels for a release to have consistent dependency metadata.
In [uv #12588](https://github.com/astral-sh/uv/issues/12588), a dependency
declared only by a Linux wheel, but guarded by a Windows marker, affected
a Windows-target resolution. Installing and testing each wheel on its own
platform need not catch that disagreement.

## Try it

Requires Python 3.10+. From a checkout:

```sh
python -m pip install .
wheelcohort examples/before --target examples/windows-cp312.json
# exit 1: only the Linux-built artifact declares winhelper for this Windows target
wheelcohort examples/after
# exit 0: both artifacts now declare the dependency with the same marker
```

The examples are **synthetic** standalone metadata sidecars. For your real
build, collect sibling jobs' wheels into one flat directory, then run:

```sh
wheelcohort dist/
wheelcohort dist/ --json > wheel-report.json
```

The directory need contain only one project and release. Each top-level
`.whl` or `.whl.metadata` file is checked, not nested directories or sdists.
You can also pass explicit paths. Sidecars are trusted input named after
their original wheel; the tool does not fetch, authenticate, or bind sidecars
to archives. Don't pass both representations of the same artifact.

### Prevent a missing build from becoming a green check

A directory scan cannot know which files you intended to build.
Pass an inventory produced **independently** of that scan, for example by
your planned build matrix. Paths and duplicate entries are rejected.

```json
["widgets-1.0-py3-none-manylinux_2_17_x86_64.whl", "widgets-1.0-py3-none-win_amd64.whl"]
```

```sh
wheelcohort dist/ --expect expected-wheel-filenames.json
```

See [the matrix release gate guide](docs/ci-release-gate.md) for a
GitHub Actions pattern that stages artifacts without collisions.

### Ask where a difference matters

On a target runner, save a complete marker environment:

```sh
wheelcohort --print-environment > target.json
wheelcohort dist/ --target target.json --extra docs --json
```

Repeat `--target` for other targets. Every input profile is projected onto
**the same target**. The question is “would a resolver reading this profile
see different active declarations?” It is *not* “can I install this wheel on
that platform?” Partial target files are refused rather than silently filling
fields from the host. For an unsupported Python version we report no active
requirements. A missing requested extra is reported separately; base
requirements still apply. Target reports omit requirements common to all groups.

Environment markers containing backslash escapes are unsupported: some
supported `packaging` versions can change their meaning when serializing and
reparsing them. wheelcohort reports `incomplete` instead of projecting an
ambiguous declaration. For double quotes inside single-quoted marker values,
it preserves the original marker spelling to avoid unsafe serialization;
equivalent spellings may consequently compare differently. URL paths are not
subject to the marker restriction.

## CI contract

| Exit | JSON status | Meaning |
|---|---|---|
| 0 | `consistent` | The supplied artifacts agree on normalized declarations for the three checked fields. |
| 1 | `different` | Two or more declaration profiles exist. Inspect the diff; neither profile is automatically authoritative. |
| 2 | `incomplete` | Cannot compare: e.g. missing inventory member, mixed releases, invalid input, too few artifacts. Command-line usage errors also exit 2 but aren't JSON reports. |

JSON schema version 1 lists deterministic profile groups and field deltas. Group
values are ordered by group ID; repeated values shared across **all** groups
are omitted from dependency and extra lists. Groups are not ranked by correctness.

We compare `Requires-Dist`, `Requires-Python` and `Provides-Extra`. We
normalize dependency and extra names, whitespace, specifier ordering, common
marker formatting, and repeated declarations. **Not a proof of logical
equivalence**: rewriting an equivalent marker or version constraint can
still cause a structural difference. A projection compares active
declarations, not the final installed graph; identical projections on
sampled targets do not prove global equivalence. An authored platform
difference is not necessarily an invalid wheel or a packaging-spec
violation. If the package supports universal resolution, prefer consistent
declarations using appropriate PEP 508 markers when those can express the
intended behavior.

Comparison is limited to ordinary wheel filenames supported by the installed
`packaging`, Core Metadata versions 1.2 and 2.1–2.6, and 4 MiB per metadata
file. This is not a wheel validator: it does not verify all metadata fields,
RECORD contents, wheel tags or the installed code. It does not audit sdists,
build provenance, variant-specific semantics, expected inventory without
`--expect`, or every possible target.

## Validation and alternatives

* [PyTorch metadata replay](docs/pytorch-sidecars.md): a historical CUDA
  platform discrepancy, a fixed stable pair, and ABI-specific differences
  that are not by themselves broken installations.

* [Rebuild comparison](docs/rebuild-comparison.md): softioc wheels from the
  same source declare different runtime requirements when built against
  different EPICS releases. An ELF check shows which changes also alter
  the inspected library name.

* Actual PyPI `tensorflow-cpu==2.19.0` CPython 3.12 Linux x86-64 / Windows x64
  sidecars: the Linux artifact alone declares
  `tensorflow-intel==2.19.0; platform_system == "Windows"`. The two
  `MarkupSafe==3.0.2` artifacts for those platforms differ in raw metadata
  bytes but agree in the three checked fields. See [reproduction](docs/reproduce.md).
* On a separate local two-wheel fixture, uv 0.13.15's offline universal
  lock recorded only the Linux-only fixture dependency; target-specific
  `uv pip compile` runs chose distinct dependencies for Linux and Windows.
  wheelcohort reported both declarations. This is a controlled demonstration,
  not a claim about all lockfiles.
* [Twine](https://twine.readthedocs.io/en/stable/) and
  [check-wheel-contents](https://github.com/jwodder/check-wheel-contents)
  both passed those two individually valid wheels. They serve different
  purposes. [wheel-inspect](https://github.com/wheelodex/wheel-inspect)
  exposed each artifact's dependencies independently; wheelcohort adds the
  cross-build comparison and CI decision. Use the tools together.

Run the test suite from a checkout: `python -m unittest discover -s tests -v`.

MIT licensed. Development and verification were AI-assisted; the published
examples do not establish independent user adoption.

