"""
Turns an attack's damage into a mix of damage types, from affixes its attacker has equipped.

Two kinds of affixes, both defined by tables in stats.py (MIXING_STATS):
- conversion: moves a percentage of a damage type (or group) to a different one, total damage is the same
- gain as extra: adds a percentage of one or many damage types to a singular damage type, increasing total damage

order: every conversion first, then every gain
"""
from __future__ import annotations
from typing import Dict, List, Tuple, TYPE_CHECKING
from ..stats import MIXING_STATS, INCREASED_DAMAGE_STATS, damageGroupMembers
if TYPE_CHECKING:
    from ..hit import Hit

Mixing = List[Tuple[str, str, float]] # (source, target, percent)

def mixingFor(entity) -> Tuple[Mixing, Mixing]:
    """(conversions, gains) from everything the entity has equipped."""
    conversions: Dict[Tuple[str, str], float] = {}
    gains: Dict[Tuple[str, str], float] = {}
    for item in getattr(entity, '_equipment', {}).values():
        if not item:
            continue
        for affix in item.stats:
            entry = MIXING_STATS.get(affix.stat)
            if entry is None or affix.value is None:
                continue
            kind, source, target = entry
            table = gains if kind == 'gain' else conversions
            table[(source, target)] = table.get((source, target), 0) + affix.value
    return ([(s, t, p) for (s, t), p in conversions.items()],
            [(s, t, p) for (s, t), p in gains.items()])

def applyMixing(hit: Hit, entity) -> float:
    """applies entity's conversions and gains to the hit. returns how much damage gains added"""
    conversions, gains = mixingFor(entity)
    if not conversions and not gains:
        return 0.0

    original = dict(hit.parts)
    outgoing: Dict[str, List[Tuple[str, float]]] = {}
    for source, target, percent in conversions:
        for part in damageGroupMembers(source):
            if part in original and part != target:
                outgoing.setdefault(part, []).append((target, percent / 100))
    for part, moves in outgoing.items():
        totalShare = sum(share for _, share in moves)
        scale = 1 / totalShare if totalShare > 1 else 1 # type cannot be converted by more than 100%
        for target, share in moves:
            moved = original[part] * share * scale
            hit.add(part, -moved)
            hit.add(target, moved)

    afterConversion = dict(hit.parts)
    totalBefore = hit.total
    for source, target, percent in gains:
        base = sum(afterConversion.get(part, 0.0) for part in damageGroupMembers(source))
        if base > 0:
            hit.add(target, base * percent / 100)
    return hit.total - totalBefore

def applyAddedDamage(hit: Hit, entity) -> None:
    """Splits the damage an entity's weapon adds as specific types (its `_damageShares`) off the hit's main type.
    Total damage is unchanged: that damage is already part of the entity's damage."""
    shares = getattr(entity, '_damageShares', None)
    if not shares:
        return
    mainType = hit.primary
    total = hit.total
    for damageType, share in shares.items():
        moved = total * share
        hit.add(mainType, -moved)
        hit.add(damageType, moved)

def applyIncreasedDamage(hit: Hit, entity) -> None:
    """Adds the entity's increased damage of specific types (its own stat, plus any group stat such as increased elemental damage)
    to the hit's pool of increases. Nothing is applied here: combat applies the whole pool once, after the class hooks have added theirs,
    so every increase on a hit is added together instead of multiplied on top of each other. See Hit.increase / Hit.applyIncreases."""
    for statKey, source in INCREASED_DAMAGE_STATS.items():
        percent = entity._stats['Bonuses'].get(statKey, 0) + entity.modifiers.total(statKey)
        if percent != 0:
            hit.increase(percent / 100, f"Increased {source.title()} Damage", damageGroupMembers(source))
