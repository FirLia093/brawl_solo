"""Presentation changes must preserve the referee protocol and recorded identities."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from hero_catalog import HERO_CATALOG
from engine.rules import encode_setup
from view import export
from ai_arena.referee import Match, Player, play
from ai_arena.registry import load_game
from ai_arena.runner import Artifact


class HeroCatalog(unittest.TestCase):
    def test_every_loadout_keeps_its_numeric_hero_and_mirrors(self):
        expected = {
            0: ("Fable", "枪手"),
            1: ("豆包 Seed", "霰弹手"),
            2: ("Grok", "掷弹兵"),
            3: ("Sol", "刺客"),
            4: ("Astra", "长弓手"),
        }
        self.assertEqual(
            {h: (hero["hero_name"], hero["hero_class"]) for h, hero in HERO_CATALOG.items()},
            expected,
        )
        registered = load_game("brawl_solo", ["adapter"])
        for hero_id, hero in HERO_CATALOG.items():
            self.assertEqual(set(hero["visual_effects"]), {"attack", "super", "g1", "g2", "s1", "s2"})
            for kit in range(4):
                starts = []
                for side in range(2):
                    with self.subTest(hero_id=hero_id, kit=kit, side=side):
                        seed = encode_setup(2, 0, kit, [hero_id, hero_id], [side, 1 - side])
                        game = registered.create("solo_m01", seed, 2)
                        info = [game.game_info(i) for i in range(2)]
                        for seat, data in enumerate(info):
                            self.assertEqual(data["hero"], hero_id)
                            self.assertEqual(data["heroes"], [hero_id, hero_id])
                            self.assertEqual((data["gadget"], data["star"]), (kit // 2 + 1, kit % 2 + 1))
                            self.assertEqual(game.observe(seat)["me"]["hero"], hero_id)
                            self.assertNotIn("controller_name", data)
                            self.assertNotIn("contestant_id", data)
                        starts.append([p["spawn"] for p in info])
                self.assertEqual(starts[0], starts[1][::-1])

    def test_two_controllers_can_export_the_same_hero(self):
        registered = load_game("brawl_solo", ["adapter"])
        artifact = Artifact.read(Path(__file__).resolve().parents[1] / "practice.py")
        players = (Player("entry-01", artifact), Player("entry-02", artifact))
        _, replay = play(Match(registered, "solo_m01", 8, players), record=True)
        with TemporaryDirectory() as tmp:
            output = Path(tmp) / "mirror.html"
            export(replay, output, {"entry-01": "DeepSeek", "entry-02": "Astra"})
            payload = output.read_text(encoding="utf-8").split("const data=", 1)[1]
        data, _ = json.JSONDecoder().raw_decode(payload)
        self.assertEqual(data["contestants"], [
            {"contestant_id": "entry-01", "controller_name": "DeepSeek"},
            {"contestant_id": "entry-02", "controller_name": "Astra"},
        ])
        self.assertEqual([p["hero"] for p in data["frames"][0][0]["people"]], [4, 4])
        self.assertEqual(data["heroes"]["4"]["hero_name"], "Astra")


if __name__ == "__main__":
    unittest.main()
