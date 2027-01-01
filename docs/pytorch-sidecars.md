# PyTorch: distinguish historical platform drift from ABI-specific metadata

[PyTorch #207773](https://github.com/pytorch/pytorch/issues/207773) reported
a Windows/Linux dependency discrepancy in a CUDA nightly. The upstream
[fix #207787](https://github.com/pytorch/pytorch/pull/207787) landed. The
original issue remains open and the fix does not cover every PyPI or
free-threaded case. Do not
treat the historical report as evidence that the current stable release
still has that problem.

The pinned metadata-only replay checks four pairs:

| Pair | wheelcohort result | Interpretation |
|---|---|---|
| 2.17.0.dev20261201+cu132, CPython 3.12 Linux/Windows | different | Historical declaration drift; Linux projection has 8 extra declarations and Windows has 4 on the other side. |
| 2.16.0+cu132, CPython 3.12 Linux/Windows | consistent | The selected stable pair agrees. |
| 2.16.0+cu134, CPython 3.14 normal/free-threaded Linux | different | The normal build declares an additional Linux/Python-version-guarded `cupti-python==13.4.0`. |
| 2.16.0+cu135, same ABI pair | different | The analogous extra declaration is `cupti-python==13.5.0`. |

These are selected artifacts, not an exhaustive release audit. The ABI
differences are not proof of invalid wheels or a failed installation. A
PEP 508 marker environment does not distinguish `cp314` from `cp314t`;
wheel compatibility tags do. wheelcohort compares declarations, not
installation compatibility or the resolved graph. Use platform/ABI-specific
installation tests for those questions.

## Reproduce

From the checkout, install `packaging==26.4` in a virtual environment, then:

```sh
python tools/replay_pytorch_sidecars.py
```

The optional script starts from eight fixed official `.whl.metadata`
URLs on `download-r2.pytorch.org`, verifies each SHA-256, compares
`Requires-Dist`, `Requires-Python` and `Provides-Extra` with the independent
`packaging.metadata` parser, and
checks the expected wheelcohort projections and native tag compatibility.
It never downloads wheel payloads, imports PyTorch or runs a GPU workload.
The default wheelcohort command remains offline. If a nightly sidecar is no
longer hosted, the replay fails rather than substituting a different artifact.
