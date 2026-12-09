"""Validate and copy a frozen bundle to a new immutable directory."""
import argparse
import hashlib
import json
import shutil
from pathlib import Path

def publish(source, target):
    source, target = Path(source), Path(target)
    if target.exists():
        raise FileExistsError(target)
    manifest = json.loads((source / "manifest.json").read_text())
    if not manifest.get("research_only"):
        raise ValueError("Research-only bundle required")
    if hashlib.sha256((source / "heads.joblib").read_bytes()).hexdigest() != manifest["artifact_sha256"]:
        raise ValueError("Artifact hash mismatch")
    target.mkdir(parents=True, exist_ok=False)
    for name in ("heads.joblib", "manifest.json"):
        shutil.copyfile(source / name, target / name)

if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("source")
    p.add_argument("target")
    a = p.parse_args()
    publish(a.source, a.target)
