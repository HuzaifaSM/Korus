import json
import random
from typing import Dict, List
from ..paths import rootPath
from ..stats import registryKey

# what a dungeon modifier with a "$affix" or "$rune" category can roll. Chosen per dungeon, so no two runs read the same
AFFINITY_CATEGORIES = ['fire', 'cold', 'lightning', 'holy', 'dark', 'arcane', 'earth', 'psychic', 'chaos', 'critical',
                       'resistance', 'health', 'regeneration', 'armour', 'evasion', 'energy_shield', 'penetration', 'elemental', 'divine']
ATTUNEMENT_CATEGORIES = ['chaos', 'growth', 'randomiser', 'mastery', 'rarity', 'manipulation', 'revealing', 'erasing']
CATEGORY_SOURCES = {'$affix': AFFINITY_CATEGORIES, '$rune': ATTUNEMENT_CATEGORIES}

# effects holding a dict can't be added together, so they gather into a list under this name instead
LIST_EFFECTS = {'guaranteed_drop': 'guaranteed_drops', 'affinity': 'affinities', 'rune_convert': 'rune_converts'}

class DungeonModifier:
    def __init__(self, name: str, modType: str, effect: str, value, description: str, weight: int = 1):
        self.name = name
        self.modType = modType  # 'positive' or 'negative'
        self.effect = effect
        self.value = value
        self.description = description
        self.weight = weight

    def __repr__(self):
        return f"<{self.name} ({self.modType})>"

def _loadModifierData() -> Dict:
    with open(rootPath('scripts', 'dungeons', 'data', 'modifiers.json'), 'r') as f:
        return json.load(f)

def _buildPools(modType: str, data: Dict) -> Dict[str, List[DungeonModifier]]:
    return {
        tierName: [
            DungeonModifier(e['name'], modType, e['effect'], e['value'], e['description'], e.get('weight', 1))
            for e in entries
        ]
        for tierName, entries in data[modType].items()
    }

_MODIFIER_DATA = _loadModifierData()
POSITIVE_POOLS = _buildPools('positive', _MODIFIER_DATA)
NEGATIVE_POOLS = _buildPools('negative', _MODIFIER_DATA)

# dungeon tier -> {pool name: weight} - shifts toward rarer, stronger pools as tier rises
TIER_POOL_WEIGHTS = {
    1: {'common': 85, 'rare': 14, 'legendary': 1, 'mythic': 0},
    2: {'common': 70, 'rare': 27, 'legendary': 3, 'mythic': 0},
    3: {'common': 52, 'rare': 35, 'legendary': 10, 'mythic': 3},
    4: {'common': 36, 'rare': 38, 'legendary': 18, 'mythic': 8},
    5: {'common': 20, 'rare': 40, 'legendary': 25, 'mythic': 15},
}

def _rollPoolName(tier: int) -> str:
    weights = TIER_POOL_WEIGHTS[min(5, max(1, tier))]
    return random.choices(list(weights.keys()), weights=list(weights.values()), k=1)[0]

def _resolveCategory(mod: DungeonModifier) -> DungeonModifier:
    """a modifier whose value names a "$affix" or "$rune" category gets its own copy with a real one rolled in"""
    if not isinstance(mod.value, dict) or mod.value.get('category') not in CATEGORY_SOURCES:
        return mod
    category = random.choice(CATEGORY_SOURCES[mod.value['category']])
    value = {**mod.value, 'category': category}
    return DungeonModifier(mod.name, mod.modType, mod.effect, value, mod.description.format(category=category.replace('_', ' ').title()), mod.weight)

def _rollModifier(pools: Dict[str, List[DungeonModifier]], tier: int, exclude: set) -> DungeonModifier:
    poolName = _rollPoolName(tier)
    if not pools.get(poolName):
        poolName = 'legendary' # not every kind of modifier has a mythic pool
    candidates = [m for m in pools[poolName] if m.name not in exclude]
    if not candidates:
        candidates = pools[poolName]
    weights = [m.weight for m in candidates]
    return _resolveCategory(random.choices(candidates, weights=weights, k=1)[0])

def rollDungeonModifiers(tier: int) -> List[DungeonModifier]:
    numPositive = random.randint(1, min(3, 1 + tier // 2))
    numNegative = random.randint(1, min(3, 1 + tier // 2))

    modifiers: List[DungeonModifier] = []
    chosenNames = set()

    for _ in range(numPositive):
        mod = _rollModifier(POSITIVE_POOLS, tier, chosenNames)
        modifiers.append(mod)
        chosenNames.add(mod.name)

    for _ in range(numNegative):
        mod = _rollModifier(NEGATIVE_POOLS, tier, chosenNames)
        modifiers.append(mod)
        chosenNames.add(mod.name)

    return modifiers

def aggregateEffects(modifiers: List[DungeonModifier]) -> Dict:
    """Flattens a modifier list into {effect_name: total_value}. 'item_quantity_and_rarity' fans out
    into both underlying effects; an effect whose value is a dict (a guaranteed drop, an affinity...) can't be added up,
    so those collect into the list LIST_EFFECTS names ('guaranteed_drop' -> 'guaranteed_drops')."""
    totals: Dict = {}

    for mod in modifiers:
        if mod.effect == 'item_quantity_and_rarity':
            totals['item_quantity'] = totals.get('item_quantity', 0) + mod.value
            totals['item_rarity'] = totals.get('item_rarity', 0) + mod.value
        elif isinstance(mod.value, dict):
            totals.setdefault(LIST_EFFECTS[mod.effect], []).append(mod.value)
        else:
            totals[mod.effect] = totals.get(mod.effect, 0) + mod.value

    return totals

def applyEnemyModifiers(enemy, effects: Dict, currentFloor: int = 0):
    """Mutates a freshly-created enemy's base stats to reflect the dungeon's active negative modifiers.
    Mirrors the mutate-then-recalculate pattern the old (pre-rework) dungeon modifiers used."""
    allStats = effects.get('enemy_all_stats', 0)
    floorStack = effects.get('floor_enemy_stack', 0) * currentFloor

    damageMult = max(0.1, 1 + (effects.get('enemy_damage', 0) + allStats + floorStack) / 100)
    healthMult = max(0.1, 1 + (effects.get('enemy_health', 0) + allStats + floorStack) / 100)
    speedMult = max(0.1, 1 + (effects.get('enemy_speed', 0) + allStats + floorStack) / 100)

    if damageMult != 1:
        enemy._baseDamage = int(enemy._baseDamage * damageMult)
    if healthMult != 1:
        enemy._baseHealth = int(enemy._baseHealth * healthMult)
    if speedMult != 1:
        enemy._baseSpeed *= speedMult

    if damageMult != 1 or healthMult != 1 or speedMult != 1:
        enemy._recalculateStats(False)

DUNGEON_MODIFIER_SOURCE = 'dungeon'

def applyPlayerStat(player, stat: str, amount: float):
    """a stat change that lasts for the rest of the dungeon, filed under its own source so clearPlayerStats can take all of it back"""
    player.modifiers.add(DUNGEON_MODIFIER_SOURCE, registryKey(stat), amount)
    player._recalculateStats(False)

def clearPlayerStats(player):
    player.modifiers.remove(DUNGEON_MODIFIER_SOURCE)
    player._recalculateStats(False)
