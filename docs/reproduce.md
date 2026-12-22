# Replay the public sidecar comparison

This **optional** helper downloads four explicitly named PyPI sidecars.
It takes no package arguments, checks each expected SHA-256, and never
downloads or executes package code. The main tool itself remains offline.

```sh
python tools/fetch_examples.py research-samples
wheelcohort research-samples/tensorflow-cpu --target examples/windows-cp312.json
# exit 1: only the Linux wheel declares tensorflow-intel==2.19.0 on this target
wheelcohort research-samples/markupsafe
# exit 0: one declaration profile, two artifacts
```

These are public **metadata-only** examples, not complete wheel downloads.
The exact filenames and pinned sidecar digests are in the helper. Both
projects have additional release artifacts; the conclusions here concern
only the four selected files.

