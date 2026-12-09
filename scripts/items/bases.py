import json
import random
from typing import Dict, List, Optional, Tuple
from .items import ItemRarity
from ..paths import rootPath

def _loadEquipmentBases() -> dict:
    with open(rootPath('scripts', 'items', 'data', 'equipmentBases.json'), 'r', encoding='utf-8') as f:
        return json.load(f)

EQUIPMENT_BASES = _loadEquipmentBases()

ARMOUR_SLOTS = ('head', 'chest', 'legs', 'feet', 'offhand')
JEWELLERY_SLOTS = ('ring', 'amulet')
EQUIPMENT_SLOTS = ('weapon', 'head', 'chest', 'legs', 'feet', 'ring', 'amulet', 'offhand', 'sigil')
EQUIPMENT_BASES_KEY = {'offhand': 'shield'} # equipment.slot -> equipmentBases.json top-level key

RARITY_MULTIPLIERS = {
    ItemRarity.COMMON: 1,
    ItemRarity.UNCOMMON: 1.2,
    ItemRarity.RARE: 1.5,
    ItemRarity.EPIC: 1.8,
    ItemRarity.LEGENDARY: 2.2,
    ItemRarity.MYTHIC: 2.5,
    ItemRarity.BLANK: 2.5,
}

def classOk(data: dict, className: Optional[str] = None) -> bool:
    requiredClass = data.get('requiredClass')
    return requiredClass is None or requiredClass == className

def bracketAnchor(pool: Dict[str, dict], level: int) -> List[Tuple[str, dict]]:
    levels = sorted({data['minLevel'] for data in pool.values() if data['minLevel'] <= level})
    if not levels:
        return []
    bracketLevels = levels[-2:]
    anchorLevel = bracketLevels[0] if len(bracketLevels) == 1 else random.choices(bracketLevels, weights=[30, 70], k=1)[0]
    return [(name, data) for name, data in pool.items() if data['minLevel'] == anchorLevel]

def selectTier(tiers: dict, level: int, className: Optional[str] = None) -> Tuple[str, dict]:
    usable = {name: data for name, data in tiers.items() if classOk(data, className)}
    if not usable:
        usable = tiers

    progression = {name: data for name, data in usable.items() if 'weight' not in data}
    specials = {name: data for name, data in usable.items() if 'weight' in data}

    candidates = bracketAnchor(progression, level) + bracketAnchor(specials, level)
    if not candidates:
        return min(usable.items(), key=lambda nd: nd[1]['minLevel'])

    weights = [data.get('weight', 100) for _, data in candidates]
    return random.choices(candidates, weights=weights, k=1)[0]

