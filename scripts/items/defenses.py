"""
Hybrid defense bases (e.g. armour + evasion) and the one set of rules for them

An item still has a single 'defenseType' string.
Pure bases are written as 'armour', 'evasion', 'energy_shield'
Hybrid bases use a key from HYBRID_BASES, e.g. 'armour_evasion'
Everything that cares about what defenses an item has references this module

Hybrid keeps a separate base value for each defense it provides ('defenseParts')
"""

from __future__ import annotations
from typing import Dict, Optional, Tuple

PURE_DEFENSES: Tuple[str, ...] = ('armour', 'evasion', 'energy_shield')
HYBRID_BASES: Dict[str, Tuple[str, ...]] = {
    'armour_evasion': ('armour', 'evasion'),
    'armour_energy_shield': ('armour', 'energy_shield'),
    'evasion_energy_shield': ('evasion', 'energy_shield')
}

# chance that a freshly rolled armour piece is hybrid
HYBRID_BASE_CHANCE = 0.2

def isHybrid(defenseType: Optional[str]) -> bool:
    return defenseType in HYBRID_BASES

def parts(defenseType: Optional[str]) -> Tuple[str, ...]:
    """defenses an item with this base provides: 1 for pure base, 2 for hybrid, none for no defenses"""
    if not defenseType:
        return ()
    return HYBRID_BASES.get(defenseType, (defenseType,))

def provides(defenseType: Optional[str], stat: str) -> bool:
    return stat in parts(defenseType)

def affixAllowed(defenseType: Optional[str], stat: str) -> bool:
    """whether an affix on 'stat' may roll on an item with this base. non-defense always allowed.
    a defense affix only rolls on the base that names it exactly: a hybrid base rolls its own hybrid affix and no pure ones,
    otherwise a well rolled hybrid would always out-scale any pure base"""
    if stat in HYBRID_BASES:
        return defenseType == stat
    if stat in PURE_DEFENSES:
        return not defenseType or defenseType == stat
    return True

def expandAffixStat(stat: str) -> Tuple[str, ...]:
    """defenses an affix on 'stat' acts on: hybrid affix spreads to each defense it names"""
    return HYBRID_BASES.get(stat, (stat,))

def partValues(defenseType: Optional[str], baseParts: Dict[str, float],
               flat: Optional[Dict[str, float]] = None, increased: Optional[Dict[str, float]] = None,
               mastery: float = 1.0) -> Dict[str, int]:
    """
    value of each defense on an item. 'baseParts' is the rolled base of each defense; 'flat' / 'increased' map a defense to the flat amonut & summed increase (0.2 = 20%) that apply to it
    'mastery' is item's multiplier (1.0 = none). rounded down once per defense, like pure base
    """
    flat = flat or {}
    increased = increased or {}
    return {
        stat: int((baseParts.get(stat, 0) + flat.get(stat, 0)) * (1 + increased.get(stat, 0)) * mastery)
        for stat in parts(defenseType)
    }

