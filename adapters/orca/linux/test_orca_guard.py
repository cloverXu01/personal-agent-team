"""Disposable guard fixtures; do not touch the service or a live Orca profile."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


class LockRecovery(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.guard = self.base / "orca_guard.py"
        self.guard.write_bytes(Path(__file__).with_name("orca_guard.py").read_bytes())
        self.lock = self.base / "profile/data/orcad.lock"
        self.lock.parent.mkdir(parents=True)
        self.record = json.dumps(dict(role="orcad", host="orca-local", identity=str(os.getuid())))
        self.lock.write_text(self.record)
        self.mark = self.base / "observed.sha256"

    def before(self):
        return subprocess.run([sys.executable, "-I", "-B", self.guard, "before"],
                              capture_output=True).returncode

    def test_unknown_or_changed_record_is_not_moved(self):
        self.assertNotEqual(self.before(), 0)
        self.mark.write_text(hashlib.sha256(self.lock.read_bytes()).hexdigest())
        self.lock.write_text(self.record + " ")
        self.assertNotEqual(self.before(), 0)
        self.assertEqual(self.lock.read_text(), self.record + " ")

    def test_refuse_live_lease_and_archive_only_after_exit(self):
        import fcntl
        self.mark.write_text(hashlib.sha256(self.lock.read_bytes()).hexdigest())
        with (self.base / "profile/.server-lease").open("a+") as lease:
            fcntl.lockf(lease, fcntl.LOCK_SH)
            self.assertNotEqual(self.before(), 0)
            self.assertTrue(self.lock.exists())
        self.assertEqual(self.before(), 0)
        self.assertFalse(self.lock.exists())
        self.assertFalse(self.mark.exists())
        self.assertEqual((self.base / "previous-orcad.lock").read_text(), self.record)


if __name__ == "__main__":
    unittest.main()
