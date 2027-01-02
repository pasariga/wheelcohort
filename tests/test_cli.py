import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from zipfile import ZipFile

from packaging.markers import default_environment
from packaging.requirements import Requirement

ROOT = Path(__file__).resolve().parents[1]
LIN = "my_tool-1.2-py3-none-manylinux_2_17_x86_64.whl"
WIN = "my_tool-1.2-py3-none-win_amd64.whl"
MAC = "my_tool-1.2-py3-none-macosx_11_0_arm64.whl"
HEADER = "Metadata-Version: 2.4\nName: My-Tool\nVersion: 1.2\n"
MEMBER = "my_tool-1.2.dist-info/METADATA"


class CLITest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)

    def write(self, name, fields="", *, raw=None, member=MEMBER, archive=False):
        data = (
            raw
            if raw is not None
            else (HEADER + fields + "\n\nSample description").encode()
        )
        path = self.base / (name if archive else name + ".metadata")
        if archive:
            with ZipFile(path, "w") as z:
                z.writestr(member, data)
        else:
            path.write_bytes(data)
        return path

    def run_cli(self, *args, code=0):
        p = subprocess.run(
            [sys.executable, str(ROOT / "wheelcohort.py"), "--json", *map(str, args)],
            text=True,
            check=False,
            capture_output=True,
        )
        self.assertEqual(p.returncode, code, (p.stdout, p.stderr))
        self.assertFalse(p.stderr, p.stderr)
        return json.loads(p.stdout)

    def env(self, **parts):
        vals = dict(default_environment(), **parts)
        path = self.base / "env.json"
        path.write_text(json.dumps(vals))
        return path

    def test_one_roundtrip_and_sidecar(self):
        self.write(LIN, "Requires-Dist: foo>=1.2", archive=True)
        self.write(WIN, "Requires-Dist: foo>=1.2")
        r = self.run_cli(self.base)
        self.assertEqual(r["groups"], [{"id": 1, "artifacts": [LIN, WIN]}])

    def test_normalization_preserves_semantics(self):
        self.write(
            WIN,
            "Provides-Extra: Test_Docs\nRequires-Dist: A.Pkg[Fast_Mode]>=1,<3; extra == 'test-docs'\nRequires-Dist: xy",
        )
        self.write(
            LIN,
            'Requires-Dist: XY\nRequires-Dist: a-pkg[fast-mode]<3,>=1; extra == "test-docs"\nProvides-Extra: test-docs\nRequires-Dist: XY',
        )
        self.assertEqual(self.run_cli(self.base)["status"], "consistent")

    def test_inactive_marker_is_not_a_witness(self):
        self.write(
            WIN, "Requires-Dist: common\nRequires-Dist: WLib; sys_platform == 'win32'"
        )
        self.write(LIN, "Requires-Dist: common")
        e = self.env(sys_platform="linux")
        r = self.run_cli("--target", e, self.base, code=1)
        self.assertFalse(r["targets"][0]["different"])
        self.assertEqual(r["differences"]["requires_dist"][0], [])
        self.assertNotIn("common", str(r["differences"]))
        e = self.env(sys_platform="win32")
        r = self.run_cli("--target", e, self.base, code=1)
        self.assertEqual(r["targets"][0]["groups"][1]["requirements"], ["wlib"])

    def test_extra_keeps_base_even_if_extra_missing(self):
        self.write(
            WIN,
            'Requires-Dist: basew\nRequires-Dist: legacy; extra != "fast"\nRequires-Dist: opt; extra == "fast"\nProvides-Extra: fast',
        )
        self.write(LIN, "Requires-Dist: basel")
        r = self.run_cli("--target", self.env(), "--extra", "fast", self.base, code=1)
        a, b = r["targets"][0]["groups"]
        self.assertEqual(
            a,
            {
                "supports_python": True,
                "provides_extra": False,
                "requirements": ["basel"],
            },
        )
        self.assertEqual(
            b,
            {
                "supports_python": True,
                "provides_extra": True,
                "requirements": ["basew", "legacy", "opt"],
            },
        )

    def test_python_boundary_uses_patch_version(self):
        self.write(WIN, "Requires-Python: >=3.12.4")
        self.write(LIN, "Requires-Python: >=3.12.0")
        r = self.run_cli(
            "--target",
            self.env(python_full_version="3.12.3", python_version="3.12"),
            self.base,
            code=1,
        )
        self.assertEqual(
            [g["supports_python"] for g in r["targets"][0]["groups"]], [True, False]
        )

    def test_stable_multi_profile(self):
        paths = [
            self.write(n, f"Requires-Dist: {d}")
            for n, d in [(LIN, "a"), (WIN, "b"), (MAC, "b")]
        ]
        r = self.run_cli(*paths, code=1)
        self.assertEqual(r, self.run_cli(*reversed(paths), code=1))
        self.assertEqual(len(r["groups"]), 2)

    def test_unrelated_fields_and_body_ignored(self):
        self.write(
            WIN,
            raw=(HEADER + "Summary: Windows\n\nRequires-Dist: not-a-header").encode(),
        )
        self.write(LIN, "Summary: Linux")
        self.assertEqual(self.run_cli(self.base)["status"], "consistent")

    def test_explicit_inventory_detects_missing(self):
        inv = self.base / "inventory.json"
        inv.write_text(json.dumps([WIN, LIN, MAC]))
        self.write(WIN)
        self.write(LIN)
        self.assertIn(MAC, self.run_cli("--expect", inv, self.base, code=2)["error"])
        self.write(MAC)
        self.assertEqual(
            self.run_cli("--expect", inv, self.base)["status"], "consistent"
        )

    def test_explicit_inventory_detects_unexpected(self):
        inv = self.base / "inventory.json"
        inv.write_text(json.dumps([WIN, LIN]))
        self.write(WIN)
        self.write(LIN)
        self.write(MAC)
        self.assertIn(
            "unexpected", self.run_cli("--expect", inv, self.base, code=2)["error"]
        )

    def test_requires_at_least_two(self):
        self.write(LIN)
        self.assertEqual(self.run_cli(self.base, code=2)["status"], "incomplete")

    def test_repeated_artifact_not_independent(self):
        self.write(LIN)
        self.write(LIN, archive=True)
        self.write(WIN)
        self.assertIn("repeated artifact", self.run_cli(self.base, code=2)["error"])

    def test_invalid_requirement_is_incomplete(self):
        self.write(WIN, "Requires-Dist: almost~???")
        self.write(LIN)
        self.assertEqual(self.run_cli(self.base, code=2)["status"], "incomplete")

    def test_escaped_marker_is_incomplete(self):
        self.write(LIN, 'Requires-Dist: helper; sys_platform == "linux"')
        slash = chr(92)
        for marker in [
            'sys_platform == "linu' + slash + 'x78"',
            'sys_platform == "broken' + slash + 'xZZ"',
            "sys_platform == 'linu" + slash * 2 + "x78'",
            'sys_platform == "linux" or os_name == "po' + slash + 'x73ix"',
        ]:
            for prefix in ["helper", "helper @ https://user@example.test/a;b.whl"]:
                with self.subTest(marker=marker, prefix=prefix):
                    self.write(WIN, "Requires-Dist: " + prefix + " ; " + marker)
                    result = self.run_cli("--target", self.env(sys_platform="linux"), self.base, code=2)
                    self.assertEqual(result["status"], "incomplete")
                    self.assertIn(WIN, result["error"])

    def test_embedded_marker_quotes_preserve_projection(self):
        # A literal must not become a new boolean expression on reparse.
        marker = """platform_release == 'r" or os_name == "posix'"""
        for prefix in ("helper", "helper @ https://user@example.test/a;b.whl"):
            with self.subTest(prefix=prefix):
                self.write(LIN, "Requires-Dist: " + prefix + " ; " + marker)
                self.write(WIN, "Requires-Dist: " + prefix + " ; os_name == 'posix'")
                result = self.run_cli(
                    "--target", self.env(platform_release="r1", os_name="posix"),
                    self.base, code=1,
                )
                self.assertTrue(result["targets"][0]["different"])
                self.assertEqual(result["targets"][0]["groups"][0]["requirements"], [])
                self.assertEqual(len(result["targets"][0]["groups"][1]["requirements"]), 1)

    def test_mixed_marker_delimiters_normalize(self):
        self.write(LIN, """Requires-Dist: helper; sys_platform == 'linux' and os_name == "posix" """)
        self.write(WIN, """Requires-Dist: helper; sys_platform == "linux" and os_name == 'posix' """)
        self.assertEqual(self.run_cli(self.base)["status"], "consistent")

    def test_apostrophe_in_double_quoted_marker(self):
        field = 'Requires-Dist: helper; platform_release == "don\'t"'
        self.write(LIN, field)
        self.write(WIN, field)
        result = self.run_cli("--target", self.env(platform_release="don't"), self.base)
        self.assertEqual(result["status"], "consistent")

    def test_direct_url_and_marker_delimiters(self):
        field = (
            "Requires-Dist: helper @ https://user@example.test/a;b%5Cname.whl"
            " ; sys_platform == 'linux' or os_name == 'a;@b'"
        )
        self.write(LIN, field)
        self.write(WIN, field)
        result = self.run_cli("--target", self.env(sys_platform="linux"), self.base)
        self.assertEqual(result["status"], "consistent")
        self.assertFalse(result["targets"][0]["different"])

    def test_url_backslash_is_not_a_marker_escape(self):
        # Do not impose a URL policy beyond the installed packaging parser.
        req = "helper @ https://example.test/a" + chr(92) + "b ; sys_platform == 'linux'"
        try:
            Requirement(req)
        except ValueError:
            self.skipTest("installed packaging rejects this URL")
        for name in (LIN, WIN):
            self.write(name, "Requires-Dist: " + req)
        self.assertEqual(self.run_cli(self.base)["status"], "consistent")

    def test_wrong_distinfo(self):
        self.write(WIN, member="other-1.2.dist-info/METADATA", archive=True)
        self.write(LIN)
        self.assertIn("directory disagrees", self.run_cli(self.base, code=2)["error"])

    def test_invalid_headers(self):
        self.write(LIN)
        for _case, body in [
            ("bad-version", HEADER.replace("2.4", "9.9")),
            ("missing-name", HEADER.replace("Name: My-Tool\n", "")),
            ("mismatch-name", HEADER.replace("My-Tool", "Other")),
            ("mismatch-version", HEADER.replace("1.2", "1.3")),
            ("duplicate-name", HEADER + "Name: Other\n"),
            ("empty-python", HEADER + "Requires-Python: \n"),
        ]:
            with self.subTest(_case):
                self.write(WIN, raw=body.encode())
                self.assertEqual(
                    self.run_cli(self.base, code=2)["status"], "incomplete"
                )

    def test_mixed_release(self):
        self.write(LIN)
        self.write(
            WIN.replace("-1.2-", "-1.3-"), raw=HEADER.replace("1.2", "1.3").encode()
        )
        self.assertIn("mixed", self.run_cli(self.base, code=2)["error"])

    def test_missing_input_and_bad_zip(self):
        w = self.base / WIN
        self.write(LIN)
        self.assertEqual(
            self.run_cli(self.base / LIN, w, code=2)["status"], "incomplete"
        )
        w.write_bytes(b"bad")
        self.assertIn(WIN, self.run_cli(self.base, code=2)["error"])

    def test_huge_sidecar(self):
        self.write(LIN)
        self.write(WIN, raw=b"A" * (4 * 1024**2 + 1))
        self.assertIn("exceeds", self.run_cli(self.base, code=2)["error"])

    def test_target_rejects_partial_host_fallback(self):
        e = self.base / "environment.json"
        e.write_text('{"sys_platform":"win32"}')
        self.write(WIN)
        self.write(LIN)
        self.assertIn(
            "full PEP 508", self.run_cli("--target", e, self.base, code=2)["error"]
        )

    def test_environment_export_roundtrip(self):
        p = subprocess.run(
            [sys.executable, str(ROOT / "wheelcohort.py"), "--print-environment"],
            check=True,
            text=True,
            capture_output=True,
        )
        e = self.base / "target.json"
        e.write_text(p.stdout)
        self.write(WIN)
        self.write(LIN)
        self.assertFalse(
            self.run_cli("--target", e, self.base)["targets"][0]["different"]
        )

    def test_not_a_solver(self):
        self.write(WIN, "Requires-Dist: a>=1")
        self.write(LIN, "Requires-Dist: a>=1.0")
        # Both spellings describe the same allowed versions, but here they are
        # compared as declarations, never claimed to prove installer behaviour.
        r = self.run_cli(self.base, code=1)
        self.assertEqual(r["status"], "different")
        self.assertFalse(r["targets"])


if __name__ == "__main__":
    unittest.main()
