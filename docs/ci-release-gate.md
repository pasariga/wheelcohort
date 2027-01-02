# Gate a multi-platform release on wheel metadata

Put one verification job after the build matrix and before any publish
job. A per-wheel validator can pass each artifact without comparing
dependencies across artifacts. Conversely, identical metadata says
nothing about whether the build produced every expected wheel. Check
**both** coverage and wheel metadata.

## Plan first, collect second

1. Before building, derive expected wheel names from your release plan:
   target Python/ABI variants, operating systems, architectures and repair
   policy. For a small fixed matrix, commit a
   [JSON array of wheel basenames](../examples/expected-wheels.json)
   before the build starts. For a dynamic matrix, generate and freeze it
   in the planning job. Do not derive it from the downloaded artifacts,
   count artifact groups as wheel coverage, or silently prune missing
   entries.
2. Upload wheels from each matrix job under a unique artifact name. Make
   empty uploads fail. Download all wheel artifacts **without** merging
   them. Check for duplicate basenames before staging a flat directory.
   If your checks run at the same stage as packaging repair, compare
   independently expected **final** names to the repaired ones, not the
   names of intermediate build products.
3. Run `wheelcohort --expect` on the staged output. A missing/extra
   artifact (exit 2) and differing declarations (exit 1) are different
   diagnoses. Use only the validated artifact set for publishing.

One build identifier does not always map to one physical file: stable-ABI
wheels may be reused, repair can change tags or filenames, and some
matrix entries are intentionally excluded. For such workflows, use a
project-specific preflight to match intended build coverage to observed
wheel tags and only then pass the resulting filename inventory to
wheelcohort. That filename list freezes the audited set but is **not**
itself the original proof of coverage. Do not assume a generic conversion
of cibuildwheel identifiers to filenames.

## GitHub Actions pattern

The following is an adaptation snippet, not a complete release workflow.
Here `build-wheels` is your existing matrix job, which uploads uniquely
named `wheels-*` artifacts containing a flat wheel directory (the
example expects at least two artifact groups), and
`expected-wheels.json` is tracked at the same release revision. For
illustration the verification job installs the source containing the marker
fix at its exact commit; use your project's normal dependency-pinning practice.

```yaml
  verify-wheels:
    needs: [build-wheels]
    runs-on: ubuntu-latest
    permissions:
      actions: read
      contents: read
    steps:
      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1
        with:
          persist-credentials: false
      - uses: actions/setup-python@5fda3b95a4ea91299a34e894583c3862153e4b97 # v7.0.0
        with:
          python-version: '3.12'
      - uses: actions/download-artifact@3e5f45b2cfb9172054b4087a40e8e0b5a5461e7c # v8.0.1
        with:
          pattern: wheels-*
          path: batches
          merge-multiple: false
      - name: Stage wheels without basename collisions
        run: python ci/stage_wheels.py batches verified-wheels
      - name: Verify inventory and dependency parity
        shell: bash
        run: |
          python -m pip install 'wheelcohort @ git+https://github.com/pasariga/wheelcohort.git@dee3b274990182a25cd4acbf3ca8b07d7ca6a0eb'
          wheelcohort verified-wheels/ --expect expected-wheels.json --json | tee wheel-report.json
      - uses: actions/upload-artifact@043fb46d1a93c77aae656e7c1c64a875d1fc6a0a # v7.0.1
        id: verified
        with:
          name: verified-wheels
          path: verified-wheels/
          if-no-files-found: error
    outputs:
      wheel-artifact-id: ${{ steps.verified.outputs.artifact-id }}
```

Copy [the staging example](../examples/stage_wheels.py) to
`ci/stage_wheels.py`. It stages only regular wheel files from flat
artifact directories, refuses a missing or empty batch, and fails on
duplicate filenames even if their bytes match. The filename expectations
are enforced separately by `wheelcohort`. The pinned download action
extracts a single matching artifact directly into `batches/`, even with
merge disabled. This multi-artifact example then fails rather than silently
trusting a collapsed layout. For a planned one-artifact job, use its flat
output with an independently expected wheel inventory. Exclude the sdist from this
wheel-only pattern; validate and consume it separately.

Set the publish job's `needs` to include `verify-wheels`; download the
artifact by `needs.verify-wheels.outputs.wheel-artifact-id`, rather than
redownloading and merging the original batches. The download-artifact
action's input name is `artifact-ids`. Use its default success gating
so a failed audit does not publish. Verify that your chosen action versions
are supported by your GitHub installation and runner.

## Try the inventory locally

From the wheelcohort checkout with wheelcohort 0.1.1 installed:

```sh
wheelcohort examples/after --expect examples/expected-wheels.json
# exit 0: the set is present and declarations agree
wheelcohort examples/before --expect examples/expected-wheels.json
# exit 1: the set is present and declarations differ
wheelcohort examples/after/*win_amd64.whl.metadata --expect examples/expected-wheels.json
# exit 2: the independent inventory describes a missing wheel
```

These are synthetic metadata sidecars, not binary wheels. Reordering
inventory entries or giving the same two inputs in the opposite order
does not change the report.

## Scope

This gate compares supplied wheel declarations; it does not install
artifacts, test compatibility, validate build provenance or assert solver
equivalence. For a later job adding wheels to an already published version,
plan and check the new set separately, then compare metadata across the
union of old and new artifacts. An audit of only the new batch cannot
detect disagreement with earlier artifacts.

A local replay of the [MarkupSafe 3.0.2 publish workflow](https://github.com/pallets/markupsafe/blob/28ace20b140d15c083e1cbc163ee6b7778ba098c/.github/workflows/publish.yaml)
used all 60 published wheels, checksum-verified from PyPI. The untouched
set passed. In controlled copies, removing one intended wheel was only
caught by the coverage check; changing one wheel's dependency declaration
was caught by wheelcohort. The published MarkupSafe artifacts did not
exhibit these injected failures, and the hosted workflow was not run.
