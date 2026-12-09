import random
from typing import List, Tuple, Optional, Dict

from .crafting.chaosRune import CHAOS_RUNES
from .crafting.erasingRune import ERASING_RUNES
from .crafting.growthRune import GROWTH_RUNES
from .crafting.randomiserRunes import RANDOMISER_RUNES
from .crafting.uniqueRunes import UNIQUE_RUNES
from .crafting.masteryRune import MASTERY_RUNES
from .crafting.rarityRune import RARITY_RUNES
from .crafting.destabilisationRune import DESTABILISATION_RUNES
from .crafting.revealingRune import REVEALING_RUNES
from .crafting.manipulationRune import MANIPULATION_RUNES
from .crafting.questRune import QUEST_RUNES
from .crafting.base import CraftingItem
from .difficulty import getActiveDifficulty

ALL_RUNES: Dict[str, Dict[str, CraftingItem]] = {
    'chaos': CHAOS_RUNES,
    'erasing': ERASING_RUNES,
    'growth': GROWTH_RUNES,
    'randomiser': RANDOMISER_RUNES,
    'unique': UNIQUE_RUNES,
    'mastery': MASTERY_RUNES,
    'rarity': RARITY_RUNES,
    'destabilisation': DESTABILISATION_RUNES,
    'revealing': REVEALING_RUNES,
    'manipulation': MANIPULATION_RUNES,
    'quest': QUEST_RUNES,
}

# 'chaos': {'chaos': ChaosRune()}

ALL_RUNES_NAMES: List[str] = [
    name for val in ALL_RUNES.values() for name in val.keys()
]

NEVER_DROPPED_CATEGORIES = frozenset({'quest'})

def calculateRuneWeight(runeMinLevel: int, enemyLevel: int, maxLevel: int, baseWeight: float = 100.0, guaranteed: bool = False) -> float:
    if enemyLevel < maxLevel:
        return
    levelDiff = enemyLevel - runeMinLevel if runeMinLevel is not None else enemyLevel

    if levelDiff < 0 and not guaranteed: # too high level
        return 0

    if enemyLevel > 90 and levelDiff <= 30:
        return baseWeight * 1.2

    if levelDiff <= 15:
        return baseWeight * 1.5

    elif levelDiff <= 30:
        return baseWeight

    elif levelDiff <= 45:
        return baseWeight * 0.7

    elif levelDiff <= 60:
        return baseWeight * 0.25

    else:
        return baseWeight * 0.1

def getDropChanceForLevel(level: int) -> Tuple[float, float]:
    if level <= 20:
        return (0.15, 0.03)
    elif level <= 40:
        return (0.225, 0.06)
    elif level <= 60:
        return (0.35, 0.10)
    elif level <= 80:
        return (0.45, 0.15)
    elif level <= 100:
        return (0.65, 0.25)
    else:
        return (0.8, 0.35)

def rollRuneDrops(level: int, quantityModifier: float = 1.0) -> List[Tuple[str, str]]:
    baseChance, multiChance = getDropChanceForLevel(level)
    baseChance = min(0.95, baseChance * quantityModifier)
    multiChance = min(0.9, multiChance * quantityModifier)

    drops = []

    if random.random() < baseChance:
        rune = _rollSingleRune(level)
        if rune:
            drops.append(rune)

        maxDrops = max(1, round((3 + (level // 12)) * quantityModifier))
        while random.random() < multiChance and len(drops) < maxDrops:
            rune = _rollSingleRune(level)
            if rune:
                drops.append(rune)

    return drops

def calculateRunePrice(rune: CraftingItem) -> int:
    level = rune.minItemLevel or 1
    rarityScore = 1000 / max(1, rune.dropWeight)
    price = 15 * level + 10 * rarityScore
    return max(10, int(price))

def rollGuaranteedRunes(level: int, count: int, minLevel: int = 0, maxLevel: int = 0, marketSafe: bool = False) -> List[Tuple[str, str]]:
    """returns [(category, runeType)]

    marketSafe: never roll runes above `level`, unique runes or perfect-tier runes"""
    drops = []
    for _ in range(count):
        rune = _rollSingleRune(level, minLevel, maxLevel, guaranteed=True, marketSafe=marketSafe)
        if rune:
            drops.append(rune)
    return drops

def _rollSingleRune(level: int, minLevel: int = 0, maxLevel: int = 0, guaranteed: bool = False, marketSafe: bool = False) -> Tuple[str, str]:
    """returns (category, runeType)"""
    validRunes = []
    weights = []

    qualityBiasExponent = getActiveDifficulty().getRuneQualityBiasExponent()

    for category, runeDict in ALL_RUNES.items():
        if category in NEVER_DROPPED_CATEGORIES:
            continue
        if marketSafe and category == 'unique':
            continue
        for runeType, rune in runeDict.items():
            if marketSafe and runeType.startswith('perfect'):
                continue
            runeMinLevel = getattr(rune, 'minItemLevel', 1)
            if marketSafe and (runeMinLevel or 0) > level:
                continue

            if minLevel:
                if (runeMinLevel or 0) < minLevel:
                    continue

            weight = calculateRuneWeight(runeMinLevel, level, maxLevel, baseWeight=rune.dropWeight, guaranteed=guaranteed)

            if weight is None:
                continue

            if qualityBiasExponent != 0:
                weight *= (100 / max(1, rune.dropWeight)) ** qualityBiasExponent

            if weight > 0:
                validRunes.append((category, runeType))
                weights.append(weight)

    if not validRunes:
        return None

    chosen = random.choices(validRunes, weights=weights, k=1)[0]
    return chosen

def getRuneObject(category: str, runeType: str) -> Optional[CraftingItem]:
    if category in ALL_RUNES and runeType in ALL_RUNES[category]:
        return ALL_RUNES[category][runeType]
    return None

def getRuneDetails(rune: CraftingItem) -> tuple[str, str]:
    """returns (runeCategory, runeType)"""
    for category in ALL_RUNES:
        for runeType in ALL_RUNES[category]:
            if ALL_RUNES[category][runeType] == rune:
                return (category, runeType)
    return None

...