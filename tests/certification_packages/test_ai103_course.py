"""Keep the published 64-row AI-103 crosswalk synchronized with the actual package."""
import json
from pathlib import Path
from runpy import run_path


def test_full_course_coverage_matches_its_package_and_reviews():
    root = Path(__file__).resolve().parents[2]
    checker = run_path(str(root / "scripts/check-ai103-course.py"))
    report, digest = checker["audit"]()
    assert report == checker["REPORT"].read_text(encoding="utf-8")
    reviews = checker["EDITION"] / "r3-reviews.json"
    record = json.loads(reviews.read_bytes())
    assert record["manifest_sha256"] == digest
    assert record["technical"]["reviewer"] != record["editorial"]["reviewer"]
