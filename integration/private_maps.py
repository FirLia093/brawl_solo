"""Transport organizer layouts in an authenticated encrypted capsule. Requires cryptography."""
import argparse
import json
from pathlib import Path
from cryptography.fernet import Fernet

ROOT = Path(__file__).resolve().parents[1]



def external(path):
    if path.resolve().is_relative_to(ROOT):
        raise ValueError("store the organizer key and decrypted layouts outside the distributable checkout")
    return path


def validate(data):
    ids = {m["id"] for m in json.loads((ROOT / "MAP_MANIFEST.json").read_bytes())["maps"]
           if m["access"] == "organizer"}
    if set(json.loads(data)) != ids:
        raise ValueError("unexpected private map pool")
    return data


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("pack", "restore"))
    parser.add_argument("key", type=Path)
    parser.add_argument("layouts", type=Path)
    parser.add_argument("capsule", type=Path, help="external encrypted handoff file")
    args = parser.parse_args()
    capsule = external(args.capsule)
    key, layouts = external(args.key), external(args.layouts)
    if args.operation == "pack":
        data = validate(layouts.read_bytes())
        secret = Fernet.generate_key()
        with key.open("xb") as f:
            f.write(secret)
        with capsule.open("xb") as f:
            f.write(Fernet(secret).encrypt(data))
    else:
        data = validate(Fernet(key.read_bytes()).decrypt(capsule.read_bytes()))
        with layouts.open("xb") as f:
            f.write(data)
