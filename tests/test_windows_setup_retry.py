from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import _setup as setup


def windows_error(code=32):
    error = PermissionError("synthetic sharing violation")
    error.winerror = code
    return error


class WindowsSetupSharingTests(unittest.TestCase):
    def test_transient_source_lock_retries_then_succeeds(self):
        launch = Mock(side_effect=[windows_error(), windows_error(33), "ok"])
        with patch.object(setup.time, "sleep") as sleep:
            self.assertEqual(setup.retry_windows_sharing(launch, "staged-opencode"), "ok")
        self.assertEqual(launch.call_count, 3)
        self.assertEqual([call.args[0] for call in sleep.call_args_list], [0.2, 0.5])

    def test_persistent_share_lock_stops_and_non_lock_is_not_retried(self):
        for error, expected in [(windows_error(), len(setup.WINDOWS_SHARING_DELAYS) + 1),
                                (FileNotFoundError("missing"), 1)]:
            callback = Mock(side_effect=error)
            with self.subTest(error=error), patch.object(setup.time, "sleep"):
                with self.assertRaises(type(error)):
                    setup.retry_windows_sharing(callback)
                self.assertEqual(callback.call_count, expected)

    def test_persistent_binary_lock_leaves_existing_binary_and_receipt(self):
        self.check_publish_failure(block_binary=True, expected_binary=b"prior executable")

    def test_receipt_lock_rolls_back_binary_and_keeps_existing_receipt(self):
        self.check_publish_failure(block_binary=False, expected_binary=b"prior executable")

    def test_receipt_lock_in_clean_install_leaves_no_unpublished_binary(self):
        self.check_publish_failure(block_binary=False, expected_binary=None, old_install=False)

    def check_publish_failure(self, *, block_binary, expected_binary, old_install=True):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            stage = root / "stage"
            stage.mkdir()
            new = stage / "candidate.exe"
            pending = stage / "new.json"
            executable = root / "opencode.exe"
            receipt = root / "opencode.json"
            new.write_bytes(b"new executable")
            pending.write_bytes(b"new receipt")
            if old_install:
                executable.write_bytes(b"prior executable")
                receipt.write_bytes(b"prior receipt")
            original_replace = Path.replace

            def replace(source, target):
                blocked = source == (new if block_binary else pending)
                if blocked:
                    raise windows_error()
                return original_replace(source, target)

            with patch.object(Path, "replace", replace), patch.object(setup.time, "sleep"):
                with self.assertRaises(PermissionError):
                    setup.publish_windows_opencode(new, executable, pending, receipt, stage)
            self.assertEqual(executable.read_bytes() if executable.exists() else None, expected_binary)
            self.assertEqual(receipt.read_bytes() if receipt.exists() else None,
                             b"prior receipt" if old_install else None)


if __name__ == "__main__":
    unittest.main()
