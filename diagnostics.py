"""Secondary performance measures, preserving the actual sample size for each rate."""

def indicators(c, seats, hero, kit):
    values = {}

    def ratio(name, numerator, denominator):
        values[name] = dict(numerator=numerator, denominator=denominator,
                            value=numerator / denominator if denominator else None)

    ratio("damage_per_attack", c["attack_damage"], c["attack_casts"])
    ratio("attacks_per_alive_minute", c["attack_casts"], c["alive_ticks"] / 1200)
    ratio("empty_ammo_in_combat", c["empty_combat_ticks"], c["combat_ticks"])
    ratio("visible_threat_hit_rate", c["visible_threats_hit"], c["visible_threats"])
    ratio("full_super_wait_seconds", c["full_to_super_ticks"] / 20, c["super_wait_samples"])
    ratio("super_damage_per_cast", c["super_damage"], c["super_casts"])
    if hero != 3:
        ratio("attack_object_hit_rate", c["attack_objects_hit"], c["attack_objects"])
    if hero == 0 and kit < 2:
        ratio("attacks_after_reload_gadget", c["attacks_after_reload_gadget"], c["gadget_casts"])
    if hero == 1 and kit % 2:
        ratio("survived_shield_window", c["shield_survived"], c["shield_triggers"])
    if hero == 2 and kit < 2:
        ratio("short_fuse_double_hit", c["short_fuse_double"], c["short_fuse_attacks"])
    if hero == 4 and kit < 2:
        ratio("push_hit_rate", c["push_hits"], c["gadget_casts"])
    if hero == 3:
        last_dashes = sum(c["last_ammo_dash_" + b] for b in ("hidden", "near", "mid", "far"))
        ratio("death_after_last_dash", c["death_after_last_dash"], last_dashes)
    for band in ("hidden", "near", "mid", "far"):
        attempts = c["attempts_" + band]
        ratio("hit_cast_rate_" + band, attempts - c["max_same_target_" + band + "_0"], attempts)
        ratio("damage_per_attack_" + band, c["damage_" + band], attempts)
    if seats == 5:
        ratio("first_share", c["firsts"], c["games"])
        ratio("top_two_share", c["top_two"], c["games"])
        ratio("first_cube_seconds", c["first_cube_ticks"] / 20, c["first_cube_samples"])
        ratio("no_cube_share", c["games"] - c["first_cube_samples"], c["games"])
        ratio("storm_max_health_lost_per_game", c["storm_fraction"], c["games"])
        ratio("first_incoming_damage_seconds", c["first_damage_ticks"] / 20, c["first_damage_samples"])
    return values
