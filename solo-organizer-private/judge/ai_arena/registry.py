from dataclasses import dataclass
from importlib import import_module
from pathlib import Path
from typing import Callable

from .data import encode, sha256
from .game import ADAPTER_VERSION, Game, GameSpec

@dataclass(frozen=True)
class RegisteredGame:
    spec: GameSpec
    fingerprint: str
    create: Callable[[str, int, int], Game]


def load_game(name: str, modules: list[str]) -> RegisteredGame:
    matches = []
    for path in dict.fromkeys(modules):
        module = import_module(path)
        spec = module.SPEC
        if not isinstance(spec, GameSpec) or spec.adapter_version != ADAPTER_VERSION:
            raise ValueError(f"unsupported adapter version in {path}")
        if spec.id == name:
            source = Path(module.__file__).resolve()
            rule_hashes = {source.name: sha256(source.read_bytes())}
            for relative in getattr(module, "RULE_FILES", ()):
                dependency = (source.parent / relative).resolve()
                if not dependency.is_relative_to(source.parent) or dependency == source:
                    raise ValueError(f"invalid rule dependency {relative!r} in {path}")
                key = dependency.relative_to(source.parent).as_posix()
                rule_hashes[key] = sha256(dependency.read_bytes())
            hashes = encode(dict(sorted(rule_hashes.items()))).encode("utf-8")
            matches.append(RegisteredGame(spec, sha256(hashes), module.create))
    if len(matches) != 1:
        raise ValueError(f"expected one registered game named {name!r}, found {len(matches)}")
    return matches[0]
