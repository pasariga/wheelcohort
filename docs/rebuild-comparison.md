# Compare a rebuilt wheel with the published release

A wheel rebuilt from the same source can declare a different dependency if
its build inputs change. Compare each rebuild with the published siblings,
not just the other rebuilds. This is useful for packages that compute
runtime requirements from the libraries they build against.

In this replay, [softioc 4.6.1](https://pypi.org/project/softioc/4.6.1/#files)
calculates its EPICS requirement from the installed build dependency.
The published wheels agree. A rebuild against a newer EPICS library
does not. A rebuild against a different prerelease/final version can
change the dependency declaration even when the inspected Linux library
name stays the same.

## Reproduce

Tested on Linux x86-64 with CPython 3.12.16, uv 0.13.15, GCC 14.2.0,
GNU readelf 2.44, and [wheelcohort 0.1.0](https://github.com/pasariga/wheelcohort/releases/tag/v0.1.0)
with packaging 26.4. The Python headers, GCC and G++ must be available.
Use an isolated working directory. These commands build third-party source
from the official release; use only inputs you trust.

Download the source archive and the three CPython 3.12 wheels from the
[PyPI release files](https://pypi.org/project/softioc/4.6.1/#files).
Save them under their original names:

| Local file | SHA-256 |
|---|---|
| `inputs/softioc-4.6.1.tar.gz` | `6e3fb7c205b70d53f9c20e250404ae413339239285842107fbc4fa3881579af5` |
| `published/softioc-4.6.1-cp312-cp312-macosx_10_13_x86_64.whl` | `4cfc8db83c05b62cac90e934f4b4e25abb0a8030a67169b77f9c9e8bc9f42dfa` |
| `published/softioc-4.6.1-cp312-cp312-manylinux2014_x86_64.whl` | `b35cc163340b30df9159ddead11fc0babdf30b7e8d757c3ef1bea4fba08cfa29` |
| `published/softioc-4.6.1-cp312-cp312-win_amd64.whl` | `0e73422ae04e568b325c9887292ca3b04e29cb56f159b2a9693c68540e5f1b7f` |

Freeze the four direct build dependencies. GCC 14 needs
`-include stdlib.h` for an older build input; use it throughout so it is
not a variable. The commands do not change the source archive.

```sh
wheelcohort published/   # 0: published siblings agree

for version in 7.0.7.99.1.2a1 7.0.7.99.1.2 7.0.11.99.0.0; do
  cat > "constraints-$version.txt" <<EOF
epicscorelibs==$version
setuptools==80.9.0
setuptools-dso==2.12.2
wheel==0.45.1
EOF
  CFLAGS="-include stdlib.h" CC=gcc CXX=g++ \
    uv build --python 3.12.16 --build-constraint "constraints-$version.txt" \
    --wheel inputs/softioc-4.6.1.tar.gz --out-dir "out-$version" || exit
  rc=0
  wheelcohort published/*.whl "out-$version"/*.whl || rc=$?
  printf '%s: wheelcohort exit %s\n' "$version" "$rc"
  if [ "$rc" -gt 1 ]; then exit "$rc"; fi
done
```

Inspect one dynamic dependency independently, without importing softioc
or loading any of its binaries. The Python snippet copies only the ELF
member to a temporary file for `readelf`.

```sh
python - published/*manylinux*.whl out-*/*.whl <<'PY'
import subprocess
import sys
import tempfile
import zipfile

for path in sys.argv[1:]:
    with zipfile.ZipFile(path) as wheel, tempfile.NamedTemporaryFile() as elf:
        [member] = [n for n in wheel.namelist()
                    if n.startswith("softioc/_extension.") and n.endswith(".so")]
        elf.write(wheel.read(member))
        elf.flush()
        output = subprocess.check_output(["readelf", "-d", elf.name], text=True)
        [needed] = [line.split("[", 1)[1].rstrip("]")
                    for line in output.splitlines()
                    if "(NEEDED)" in line and "[libdbCore.so." in line]
        print(path.split("/", 1)[0], needed)
PY
```

| Linux input | wheelcohort exit compared with published siblings | Lower bound of `epicscorelibs` | `DT_NEEDED` for `libdbCore` |
|---|---:|---|---|
| Published wheel | 0 (published set alone) | `>=7.0.7.99.1.2a1` | `libdbCore.so.7.0.7.99.1` |
| Rebuilt with `7.0.7.99.1.2a1` | 0 | `>=7.0.7.99.1.2a1` | `libdbCore.so.7.0.7.99.1` |
| Rebuilt with `7.0.7.99.1.2` | 1 | `>=7.0.7.99.1.2` | `libdbCore.so.7.0.7.99.1` |
| Rebuilt with `7.0.11.99.0.0` | 1 | `>=7.0.11.99.0.0` | `libdbCore.so.7.0.11.99.0` |

Compare one rebuild at a time: the rebuilds share a wheel filename but
are different experiments. A metadata match is not proof of ABI parity
or of a working installation. A matching SONAME is not proof that even
one library is ABI-compatible. Conversely, a metadata difference does not
prove any binary changed. This replay checks declarations and one ELF
dependency name; it does not rerun the historical
[uv installation report](https://github.com/astral-sh/uv/issues/17378),
test modern resolver behavior, or imply upstream adoption.
