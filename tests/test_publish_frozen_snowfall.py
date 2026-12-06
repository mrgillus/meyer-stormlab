import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from publish_frozen_snowfall import publish

class PublishTests(unittest.TestCase):
    def test_add_only_and_hash(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "source"
            source.mkdir()
            target = Path(tmp) / "target"
            payload = b"synthetic artifact"
            (source / "heads.joblib").write_bytes(payload)
            (source / "manifest.json").write_text(json.dumps({
                "research_only": True, "artifact_sha256": hashlib.sha256(payload).hexdigest()}))
            publish(source, target)
            self.assertEqual((target / "heads.joblib").read_bytes(), payload)
            with self.assertRaises(FileExistsError):
                publish(source, target)
            (source / "heads.joblib").write_bytes(b"changed")
            with self.assertRaises(ValueError):
                publish(source, Path(tmp) / "bad")
            self.assertFalse((Path(tmp) / "bad").exists())
