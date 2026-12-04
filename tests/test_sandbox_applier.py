import json, tempfile
from pathlib import Path
from django.test import SimpleTestCase
from core_policy.sandbox_applier import apply_sandbox_write, verify_content_by_ext

class SandboxApplierTests(SimpleTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
    def tearDown(self):
        self.tmp.cleanup()
    def test_exts_and_line_limit(self):
        self.assertEqual(verify_content_by_ext("a.py", "x = 1\n"), [])
        self.assertNotEqual(verify_content_by_ext("b.py", "def f^(:\n"), [])
        self.assertEqual(verify_content_by_ext("c.html", "^<p^>{{ v }}^</p^>\n"), [])
        self.assertNotEqual(verify_content_by_ext("d.html", "^<p^>{{ v }^</p^>\n"), [])
        self.assertEqual(verify_content_by_ext("e.js", "const ok = [1, 2];\n"), [])
        self.assertNotEqual(verify_content_by_ext("f.js", "const bad = [1, 2;\n"), [])
        self.assertEqual(verify_content_by_ext("g.css", ".a { color: #000; }\n"), [])
        self.assertNotEqual(verify_content_by_ext("h.css", ".a { color: #000;\n"), [])
        self.assertNotEqual(verify_content_by_ext("long.py", "x = 1\n" * 300), [])
    def test_snapshot_3_and_smart_cp(self):
        rel = "pkg/m.py"
        for i in range(1, 6):
            r = apply_sandbox_write(rel, f"V = {i}\n", zone="vibe_sys", sandbox_root=self.root)
            self.assertTrue(r["ok"])
            self.assertTrue(r["checkpoint"]["created"])
        sdir = self.root / ".sandbox_snapshots" / rel
        self.assertEqual(sorted(x.name for x in sdir.glob("snap_*.bak")), ["snap_1.bak", "snap_2.bak", "snap_3.bak"])
        dup = apply_sandbox_write(rel, "V = 5\n", zone="vibe_sys", sandbox_root=self.root)
        self.assertFalse(dup["checkpoint"]["created"])
        data = json.loads((self.root / ".sandbox_snapshots" / "smart_checkpoints.json").read_text(encoding="utf-8"))
        self.assertEqual(len(data["vibe_sys:" + rel]), 5)



    def test_restore_snapshot_rotation(self):
        from core_policy.sandbox_applier import restore_file_snapshot
        with tempfile.TemporaryDirectory() as tmp:
            for i in range(1, 5):
                apply_sandbox_write("snap_test.py", f"V = {i}\n", zone="vibe_sys", sandbox_root=tmp)
            missing = restore_file_snapshot("no_snap_test.py", version=1, zone="vibe_sys", sandbox_root=tmp)
            self.assertFalse(missing["enabled"] if "enabled" in missing else missing["0"] if "0" in missing else missing[""] if "" in missing else missing["ok"])
            res = restore_file_snapshot("snap_test.py", version=1, zone="vibe_sys", sandbox_root=tmp)
            self.assertTrue(res["enabled"] if "enabled" in res else res["ok"])
            self.assertIn("snap_1.bak", res["restored_from"])

    def test_restore_each_snapshot_version_and_content(self):
        from core_policy.sandbox_applier import restore_file_snapshot
        rel = "pkg/snap_versions.py"
        for v in range(1, 5):
            r = apply_sandbox_write(rel, f"VER = {v}\n", zone="vibe_sys", sandbox_root=self.root)
            self.assertTrue(r["ok"])
        sdir = self.root / ".sandbox_snapshots" / rel
        expected_by_ver = {
            1: (sdir / "snap_1.bak").read_text(encoding="utf-8"),
            2: (sdir / "snap_2.bak").read_text(encoding="utf-8"),
            3: (sdir / "snap_3.bak").read_text(encoding="utf-8"),
        }
        for ver in (1, 2, 3):
            apply_sandbox_write(rel, f"VER = 90 + {ver}\n", zone="vibe_sys", sandbox_root=self.root)
            exp_text = (sdir / f"snap_{ver}.bak").read_text(encoding="utf-8")
            res = restore_file_snapshot(rel, version=ver, zone="vibe_sys", sandbox_root=self.root)
            self.assertTrue(res["ok"])
            self.assertIn(f"snap_{ver}.bak", res["restored_from"])
            self.assertEqual((self.root / rel).read_text(encoding="utf-8"), exp_text)
        self.assertEqual(expected_by_ver[1], "VER = 3\n")

