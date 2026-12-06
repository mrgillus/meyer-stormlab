import sys
import unittest
import urllib.error
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import net_retry  # noqa: E402


class RetryTests(unittest.TestCase):
    def test_retries_then_succeeds(self):
        calls = []

        def fn():
            calls.append(1)
            if len(calls) < 3:
                raise urllib.error.URLError(OSError(101, "Network is unreachable"))
            return "ok"
        self.assertEqual(net_retry.retry(fn, sleep=lambda s: None), "ok")
        self.assertEqual(len(calls), 3)

    def test_gives_up(self):
        def fn():
            raise urllib.error.URLError("down")
        with self.assertRaises(urllib.error.URLError):
            net_retry.retry(fn, sleep=lambda s: None)

    def test_client_error_not_retried(self):
        calls = []

        def fn():
            calls.append(1)
            raise urllib.error.HTTPError("u", 404, "nf", {}, None)
        with self.assertRaises(urllib.error.HTTPError):
            net_retry.retry(fn, sleep=lambda s: None)
        self.assertEqual(len(calls), 1)


if __name__ == "__main__":
    unittest.main()
