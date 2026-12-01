"""Display and art metadata keyed by the stable referee hero IDs."""

import json
from pathlib import Path

CATALOG_PATH = Path(__file__).parent / "assets" / "heroes" / "catalog.json"
HERO_CATALOG = {
    hero["hero_id"]: hero
    for hero in json.loads(CATALOG_PATH.read_text(encoding="utf-8"))
}
