"""Two synthetic published editions for the isolated Playwright catalog and switch tests."""
import json
from pathlib import Path
import sys
import tempfile

from test_package_store import POLICY, PackageStore, approve, write_bundle
from test_package_validation import bundle, store


def publish_editions(path):
    if (path.parent.parent != Path(tempfile.gettempdir()).resolve()
            or not path.parent.name.startswith("cloudforge-coach-e2e-")
            or path.name != "certifications.sqlite3"):
        raise ValueError("Use the coach fixture's disposable registry")
    registry = PackageStore(path, POLICY)
    for name, value, answer in (("North", "4", "a"), ("South", "2", "b")):
        descriptor, blobs = bundle()
        manifest = descriptor["manifest"]
        manifest.update(certification_id=name.lower(), title=f"{name} practice")
        lesson = manifest["activities"]["intro"]
        instruction = json.loads(blobs.pop(lesson["content_sha256"]))
        instruction.update(title=f"{name} reading", worked_example=f"The {name} value is {value}.")
        lesson["content_sha256"] = store(blobs, instruction)
        question = manifest["activities"]["check"]
        prompt = json.loads(blobs.pop(question["content_sha256"]))
        prompt["prompt"] = f"Which value was printed for {name}?"
        question["content_sha256"] = store(blobs, prompt)
        del blobs[question["private_grading_sha256"]]
        question["private_grading_sha256"] = store(blobs, {
            "correct_option_id": answer, "explanation": f"The {name} example printed {value}.",
        })
        source = write_bundle(path.parent / name, (descriptor, blobs))
        approved = approve(registry, registry.stage(source))
        registry.activate("training", name.lower(), "2026.1", approved["package_revision"], 0)


if __name__ == "__main__":
    publish_editions(Path(sys.argv[1]).resolve())
