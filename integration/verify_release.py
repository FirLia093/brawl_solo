"""Rebuild current development archives and check the public delivery contract."""
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from package import OUTPUT_ZIP, build, verify_player_kit


def verify():
    receipts = {}
    required = ("README RULES HEROES API RESOURCE_LIMITS CONDITIONS ARCHITECTURE SECURITY HANDOFF "
                "ORGANIZER AGENTS docs/EVENT_CONDITIONS").split()
    for name in required:
        if not (ROOT / (name + ".md")).is_file():
            raise ValueError("missing release document: " + name)

    from integration.audit_exposure import audit
    if audit()["findings"]:
        raise ValueError("private material found in publishable tree")
    with TemporaryDirectory() as scratch:
        for sparring, original in ((False, OUTPUT_ZIP), (True, ROOT/"dist/AI乱斗_第一期_Solo_正式陪练开发包.zip")):
            rebuilt, digest = build(Path(scratch)/original.name, sparring=sparring)
            if rebuilt.read_bytes() != original.read_bytes():
                raise ValueError(f"package does not reproduce: {original.name}")
            with ZipFile(original) as archive:
                expected = {"solo_m01", "solo_m02", "solo_m03"}
                if set(json.loads(archive.read("maps/solo_public.json"))) != expected:
                    raise ValueError("unexpected public maps")
                receipts[original.name] = dict(sha256=digest, files=len(archive.namelist()))
        verify_player_kit(OUTPUT_ZIP)
    return dict(packages=receipts)


if __name__ == "__main__":
    print(json.dumps(verify(), ensure_ascii=True))
