import tempfile
from pathlib import Path
from django.test import SimpleTestCase
from chat_ui.services.env_backup_service import apply_sandbox_file, restore_sandbox_file


class EnvBackupServiceApplierTests(SimpleTestCase):
    def test_apply_and_restore_via_service(self):
        with tempfile.TemporaryDirectory() as tmp:
            sb = Path(tmp) / "sandbox"
            sb.mkdir(parents=True, exist_ok=True)
            r1 = apply_sandbox_file("mod_check.py", "VAL = 1\n", zone="vibe_sys", sandbox_root=sb)
            self.assertTrue(r1["ok"])
            r2 = apply_sandbox_file("mod_check.py", "VAL = 2\n", zone="vibe_sys", sandbox_root=sb)
            self.assertTrue(r2["ok"])
            self.assertEqual((sb / "mod_check.py").read_text(encoding="utf-8"), "VAL = 2\n")
            restored = restore_sandbox_file("mod_check.py", version=1, zone="vibe_sys", sandbox_root=sb)
            self.assertTrue(restored["ok"])
            self.assertEqual((sb / "mod_check.py").read_text(encoding="utf-8"), "VAL = 1\n")

    def test_reject_invalid_syntax_via_service(self):
        with tempfile.TemporaryDirectory() as tmp:
            sb = Path(tmp) / "sandbox"
            sb.mkdir(parents=True, exist_ok=True)
            bad = apply_sandbox_file("broken.py", "def bad(:\n    pass\n", zone="vibe_sys", sandbox_root=sb)
            self.assertFalse(bad["ok"])
            self.assertFalse((sb / "broken.py").exists())
