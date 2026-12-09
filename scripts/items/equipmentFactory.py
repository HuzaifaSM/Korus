import random
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Set, Tuple
from .affixes import Affix, affixPoolKey, getMaxAffixTier, getTieredAffix, limitAddedDamage, rollAffix
from .bases import ARMOUR_SLOTS, EQUIPMENT_BASES, EQUIPMENT_BASES_KEY, RARITY_MULTIPLIERS, classOk, selectTier
from .defenses import HYBRID_BASES, HYBRID_BASE_CHANCE, PURE_DEFENSES, affixAllowed, isHybrid
from .equipment import Equipment
from .items import ItemRarity
from .mythicAffixes import MythicAffix, rollMythicAffix
from ..events.bus import bus
from ..events.worldEvents import ItemChanged
from ..stats import DAMAGE_TYPES

RANDOM_SLOTS = ['weapon', 'head', 'chest', 'legs', 'feet', 'ring', 'amulet']

WEAPON_HANDEDNESS_WEIGHTS = {'one_handed': 65, 'two_handed': 35}
WEAPON_TYPE_WEIGHTS = {
    'one_handed': {'sword': 1, 'axe': 1, 'dagger': 1, 'mace': 1, 'claw': 1},
    'two_handed': {'sword': 1, 'axe': 1, 'mace': 1, 'quarterstaff': 1, 'maul': 1, 'spear': 1},
}

AFFIX_COUNT_CHOICES = {
    ItemRarity.COMMON: [1],
    ItemRarity.UNCOMMON: [1, 2],
    ItemRarity.RARE: [2],
    ItemRarity.EPIC: [2, 3],
    ItemRarity.LEGENDARY: [3],
    ItemRarity.MYTHIC: [3, 3, 4],
    ItemRarity.BLANK: [4],
}

RARITY_TIER_BIAS = {
    ItemRarity.COMMON: 0.0,
    ItemRarity.UNCOMMON: 0.05,
    ItemRarity.RARE: 0.15,
    ItemRarity.EPIC: 0.25,
    ItemRarity.LEGENDARY: 0.4,
    ItemRarity.MYTHIC: 0.5,
}

@dataclass
class BaseRoll:
    """everything an item inherits from its base type, before affixes"""
    baseTypeName: Optional[str] = None
    implicits: Dict[str, float] = field(default_factory=dict)
    defenseType: Optional[str] = None
    defenseValue: int = 0
    defenseParts: Dict[str, int] = field(default_factory=dict) # hybrid bases only: the rolled base of each defense
    damage: int = 0
    damageType: Optional[str] = None
    twoHanded: bool = False
    sigilType: Optional[str] = None

class EquipmentFactory:
    @staticmethod
    def create(level: int, slot: str, rarity: ItemRarity, className: Optional[str] = None, playerName: Optional[str] = None,
               market: bool = False, marketAffixChance: float = 0.3, nonMarketTierBoost: int = 0,
               fillAffixes: bool = False, tierBiasBonus: float = 0.0) -> Equipment:
        if slot == 'any':
            slot = random.choice(RANDOM_SLOTS)

        base = EquipmentFactory.rollBase(slot, level, rarity, className)

        numPrefixes, numSuffixes = EquipmentFactory._affixCounts(level, rarity)

        mythicAffix = None
        if rarity == ItemRarity.MYTHIC:
            mythicAffix = rollMythicAffix(EquipmentFactory._mythicBucket(slot, base.sigilType), level, rarity)
            if mythicAffix:
                for line in mythicAffix.lines:
                    if line.effect == 'affix_slot_bonus':
                        bonus = int(line.values.get('x', 0))
                        if line.meta.get('kind') == 'prefix':
                            numPrefixes += bonus
                        else:
                            numSuffixes += bonus
                    elif line.effect == 'damage_type_double':
                        forcedType = line.meta.get('damage_type')
                        if forcedType:
                            base.damageType = forcedType

        poolKey = affixPoolKey(slot, base.twoHanded, base.sigilType)
        tierBias = min(1.0, min(0.5, level / 200) + RARITY_TIER_BIAS.get(rarity, 0.0) + tierBiasBonus)

        marketUsed = 0
        prefixes, marketUsed = EquipmentFactory._rollAffixes(
            'prefixes', numPrefixes, poolKey, level, rarity, tierBias, base.defenseType, market, marketAffixChance, nonMarketTierBoost, marketUsed, fillAffixes)
        suffixes, marketUsed = EquipmentFactory._rollAffixes(
            'suffix', numSuffixes, poolKey, level, rarity, tierBias, base.defenseType, market, marketAffixChance, nonMarketTierBoost, marketUsed, fillAffixes)

        defenseValue, damage = EquipmentFactory._foldPrefixesIntoBase(base, prefixes)

        defenses, damages = {}, {}
        if slot in ARMOUR_SLOTS:
            defenses = {'defenseType': base.defenseType, 'baseDefenseValue': base.defenseValue, 'defenseValue': defenseValue,
                        'baseDefenseParts': base.defenseParts, 'defenseParts': base.defenseParts}
        elif slot == 'weapon':
            damages = {'damage': damage, 'baseDamage': base.damage, 'damageType': base.damageType, 'twoHanded': base.twoHanded}

        item = Equipment(slot, rarity, defenses, damages, base.implicits, prefixes, suffixes, numPrefixes, numSuffixes, level,
                         baseTypeName=base.baseTypeName)

        item.mythicAffix = mythicAffix
        if item.mythicAffix:
            item._generateName()

        return EquipmentFactory._finish(item, playerName)

    @staticmethod
    def createBlank(level: int, slot: str, className: Optional[str] = None, playerName: Optional[str] = None) -> Equipment:
        if slot == 'any':
            slot = random.choice(RANDOM_SLOTS)

        base = EquipmentFactory.rollBase(slot, level, ItemRarity.BLANK, className)

        item = Equipment(
            slot, ItemRarity.BLANK,
            {'defenseType': base.defenseType, 'defenseValue': base.defenseValue, 'baseDefenseValue': base.defenseValue,
             'baseDefenseParts': base.defenseParts, 'defenseParts': base.defenseParts},
            {'damage': base.damage, 'baseDamage': base.damage, 'damageType': base.damageType, 'twoHanded': base.twoHanded},
            base.implicits,
            [], [],
            4, 4,
            level,
            maxEntropy=float('inf'),
            baseTypeName=base.baseTypeName,
        )
        return EquipmentFactory._finish(item, playerName)

    @staticmethod
    def rollBase(slot: str, level: int, rarity: ItemRarity, className: Optional[str] = None) -> BaseRoll:
        if slot in ARMOUR_SLOTS:
            defenseType, defenseValue, implicits, tierName, defenseParts = EquipmentFactory._rollDefenseBase(slot, level, rarity, className=className)
            return BaseRoll(tierName, implicits, defenseType=defenseType, defenseValue=defenseValue, defenseParts=defenseParts)

        if slot == 'weapon':
            twoHanded, _, tierName, tierData = EquipmentFactory._pickWeaponBase(level, className)
            damage = EquipmentFactory.rollRangeValue(tierData['damageMin'], tierData['damageMax'], rarity, level)
            damageType = None # a weapon's types come from its added-damage affixes now, not from a random base type
            implicits = EquipmentFactory.rollImplicits(tierData.get('implicits', {}))
            damage += implicits.get('damage', 0)  # fold weapon 'damage' implicit into the damage once, here only
            return BaseRoll(tierName, implicits, damage=damage, damageType=damageType, twoHanded=twoHanded)

        if slot in ('ring', 'amulet'):
            tierName, implicits = EquipmentFactory._pickFromFamilies(EQUIPMENT_BASES[slot], level, className)
            return BaseRoll(tierName, implicits)

        if slot == 'sigil':
            category = random.choice(['offensive', 'defensive'])
            tierName, implicits = EquipmentFactory._pickFromFamilies(EQUIPMENT_BASES['sigil'][category], level, className)
            return BaseRoll(tierName, implicits, sigilType=category)

        return BaseRoll()

    @staticmethod
    def rollRangeValue(baseMin: float, baseMax: float, rarity: ItemRarity, level: int, halveForES: bool = False) -> int:
        """shared rarity/level scaling used by both the damage and defense base rolls"""
        multiplier = RARITY_MULTIPLIERS.get(rarity, 1) + level / 100
        if halveForES:
            multiplier = round(multiplier / 2, 3)
        return random.randint(int(baseMin * multiplier), int(baseMax * multiplier))

    @staticmethod
    def rollImplicits(raw: dict) -> dict:
        return {stat: EquipmentFactory.rollImplicitRange(v) if isinstance(v, dict) else v for stat, v in raw.items()} # a few bases list a min/max range that was never rolled

    @staticmethod
    def rollImplicitRange(rng: dict) -> float:
        if isinstance(rng['min'], float) or isinstance(rng['max'], float):
            return round(random.uniform(rng['min'], rng['max']), 2)
        return random.randint(rng['min'], rng['max'])

    @staticmethod
    def boostAffixTier(affix: Affix, boost: int) -> Optional[Affix]:
        """returns a copy of affix rolled 'boost' tiers higher, clamped to max tier, or None if already maxed."""
        kind = 'prefixes' if affix.kind == 'prefix' else 'suffixes'
        baseId = affix.id.rsplit('_t', 1)[0]
        maxTier = getMaxAffixTier(affix.slot, kind, affix.id, affixPool='affixes')
        if not maxTier:
            return None
        targetTier = min(maxTier, affix.tier + boost)
        if targetTier <= affix.tier:
            return None
        newAffix = getTieredAffix(affix.slot, kind, affixId=f"{baseId}_t{targetTier}", affixPool='affixes')
        if newAffix:
            newAffix.rollValue()
        return newAffix

    @staticmethod
    def rerollBaseType(item: Equipment) -> bool:
        if not item.baseTypeName:
            return False
        if item.slot == 'weapon':
            return EquipmentFactory._rerollWeaponBase(item)
        if item.slot in ARMOUR_SLOTS:
            return EquipmentFactory._rerollArmourBase(item)
        if item.slot in ('ring', 'amulet'):
            return EquipmentFactory._rerollAccessoryBase(item)
        return False

    @staticmethod
    def _finish(item: Equipment, playerName: Optional[str]) -> Equipment:
        item.update()
        item.durability = item.maxDurability
        if playerName is not None:
            bus.emit(ItemChanged(item, playerName))
        return item

    @staticmethod
    def _affixCounts(level: int, rarity: ItemRarity) -> Tuple[int, int]:
        choices = AFFIX_COUNT_CHOICES[rarity]
        extra = min(3, level // 34)
        return random.choice(choices) + extra, random.choice(choices) + extra

    @staticmethod
    def _mythicBucket(slot: str, sigilType: Optional[str]) -> str:
        if slot == 'offhand':
            return 'shield'
        if slot == 'sigil':
            return f'sigil_{sigilType}'
        return slot

    @staticmethod
    def _rollAffixes(kind: str, count: int, poolKey: str, level: int, rarity: ItemRarity, tierBias: float, defenseType: Optional[str],
                     market: bool, marketAffixChance: float, nonMarketTierBoost: int, marketUsed: int,
                     fillAffixes: bool = False) -> Tuple[List[Affix], int]:
        """marketUsed is carried from prefixes into suffixes, so first market affix is guaranteed once across both"""
        affixes: List[Affix] = []
        excludedIds: Set[str] = set()
        for _ in range(count):
            if market and (marketUsed == 0 or random.random() < marketAffixChance):
                affixPool = 'market'
                marketUsed += 1
            else:
                affixPool = 'affixes'

            affix = rollAffix(poolKey, kind, level, rarity, excludedIds, affixPool, tierBias, defenseType, noEmpty=fillAffixes)
            if affix and affixPool == 'affixes' and nonMarketTierBoost > 0:
                affix = EquipmentFactory.boostAffixTier(affix, nonMarketTierBoost) or affix
            if affix:
                affixes.append(affix)
                excludedIds.add(affix.id.rsplit('_t', 1)[0])
                limitAddedDamage(affixes, excludedIds)

        return affixes, marketUsed

    @staticmethod
    def _foldPrefixesIntoBase(base: BaseRoll, prefixes: List[Affix]) -> Tuple[int, int]:
        """applies the flat and increased prefixes that modify base value itself. returns (defenseValue, damage)"""
        if isHybrid(base.defenseType):
            return base.defenseValue, base.damage # a hybrid's affixes are folded in per defense when the item updates
        if base.defenseType and base.defenseValue > 0:
            statName = base.defenseType
        elif base.damage > 0:
            statName = 'damage'
        else:
            return base.defenseValue, base.damage

        flat = 0
        increased = 0
        for affix in prefixes:
            if affix.stat == statName:
                if affix.isFlat:
                    flat += affix.value
                elif affix.isIncreased:
                    increased += affix.value / 100

        if statName == 'damage':
            return base.defenseValue, round((base.damage + flat) * (1 + increased))
        return int((base.defenseValue + flat) * (1 + increased)), base.damage

    @staticmethod
    def _rollDefenseBase(slot: str, level: int, rarity: ItemRarity, defenseType: Optional[str] = None,
                         className: Optional[str] = None) -> Tuple[str, int, dict, str, Dict[str, int]]:
        """returns (selectedType, defenseValue, implicits, tierName, defenseParts). defenseParts is empty unless the base is a hybrid"""
        slotBases = EQUIPMENT_BASES[EQUIPMENT_BASES_KEY.get(slot, slot)]
        if defenseType is None and HYBRID_BASE_CHANCE and random.random() < HYBRID_BASE_CHANCE:
            selectedType = random.choice([hybrid for hybrid in HYBRID_BASES if hybrid in slotBases])
            tierName, tierData = selectTier(slotBases[selectedType], level, className)
            defenseParts = {
                stat: EquipmentFactory.rollRangeValue(rng['defenseMin'], rng['defenseMax'], rarity, level, halveForES=(stat == 'energy_shield'))
                for stat, rng in tierData['parts'].items()
            }
            implicits = EquipmentFactory.rollImplicits(tierData.get('implicits', {}))
            return selectedType, sum(defenseParts.values()), implicits, tierName, defenseParts

        selectedType = defenseType or random.choice(['armour', 'evasion', 'energy_shield'])
        tiers = slotBases[selectedType]
        tierName, tierData = selectTier(tiers, level, className)

        defenseValue = EquipmentFactory.rollRangeValue(
            tierData['defenseMin'], tierData['defenseMax'], rarity, level, halveForES=(selectedType == 'energy_shield')
        )
        implicits = EquipmentFactory.rollImplicits(tierData.get('implicits', {}))
        return selectedType, defenseValue, implicits, tierName, {}

    @staticmethod
    def _pickWeaponBase(level: int, className: Optional[str] = None) -> Tuple[bool, str, str, dict]:
        """returns (twoHanded, weaponType, tierName, tierData)"""
        handedness = random.choices(
            list(WEAPON_HANDEDNESS_WEIGHTS), weights=list(WEAPON_HANDEDNESS_WEIGHTS.values()), k=1
        )[0]
        typeWeights = WEAPON_TYPE_WEIGHTS[handedness]
        weaponType = random.choices(list(typeWeights), weights=list(typeWeights.values()), k=1)[0]
        tiers = EQUIPMENT_BASES['weapons'][handedness][weaponType]
        tierName, tierData = selectTier(tiers, level, className)
        return handedness == 'two_handed', weaponType, tierName, tierData

    @staticmethod
    def _pickFromFamilies(entries: dict, level: int, className: Optional[str] = None) -> Tuple[Optional[str], dict]:
        families: Dict[str, dict] = {}
        for name, data in entries.items():
            statKey = next(iter(data['implicits']))
            families.setdefault(statKey, {})[name] = data

        eligibleFamilies = {
            stat: fam for stat, fam in families.items()
            if any(d['minLevel'] <= level and classOk(d, className) for d in fam.values())
        }
        if not eligibleFamilies:
            return None, {}

        def familyWeight(fam: dict) -> float:
            eligible = [d for d in fam.values() if d['minLevel'] <= level and classOk(d, className)]
            newest = max(eligible, key=lambda d: d['minLevel'])
            return newest.get('weight', 100)

        statOptions = list(eligibleFamilies.keys())
        familyWeights = [familyWeight(eligibleFamilies[stat]) for stat in statOptions]
        chosenStat = random.choices(statOptions, weights=familyWeights, k=1)[0]
        tierName, tierData = selectTier(eligibleFamilies[chosenStat], level, className)
        return tierName, EquipmentFactory._rollFamilyImplicits(tierData, chosenStat)

    @staticmethod
    def _rollFamilyImplicits(tierData: dict, chosenStat: str) -> dict:
        result = {chosenStat: EquipmentFactory.rollImplicitRange(tierData['implicits'][chosenStat])}
        for extraStat, extraVal in tierData.get('extraImplicits', {}).items():
            result[extraStat] = EquipmentFactory.rollImplicitRange(extraVal) if isinstance(extraVal, dict) else extraVal
        return result

    @staticmethod
    def _findCurrentBase(pools: Dict[str, dict], baseTypeName: str) -> Optional[Tuple[str, dict]]:
        for poolName, tiers in pools.items():
            if baseTypeName in tiers:
                return poolName, tiers[baseTypeName]
        return None

    @staticmethod
    def _rerollWeaponBase(item: Equipment) -> bool:
        weaponTypes = EQUIPMENT_BASES['weapons']['two_handed' if item.twoHanded else 'one_handed']

        current = EquipmentFactory._findCurrentBase(weaponTypes, item.baseTypeName)
        if current is None:
            return False
        currentType, currentData = current
        currentLevel = currentData['minLevel']
        currentClass = currentData.get('requiredClass')

        candidates = [
            (name, data) for wType, tiers in weaponTypes.items() if wType != currentType
            for name, data in tiers.items()
            if data['minLevel'] == currentLevel and data.get('requiredClass') == currentClass
        ]
        if not candidates:
            return False

        weights = [data.get('weight', 100) for _, data in candidates]
        tierName, tierData = random.choices(candidates, weights, k=1)[0]
        item.baseDamage = EquipmentFactory.rollRangeValue(tierData['damageMin'], tierData['damageMax'], item.rarity, item.level)
        item.baseDamage += tierData.get('implicits', {}).get('damage', 0)
        item.damage = item.baseDamage
        item.implicits = EquipmentFactory.rollImplicits(tierData.get('implicits', {}))
        item.baseTypeName = tierName
        return True

    @staticmethod
    def _rerollArmourBase(item: Equipment) -> bool:
        """rerolls into any other defense base of the same tier: pure or hybrid. Defense prefixes the new base can't carry are converted"""
        defenseTypes = EQUIPMENT_BASES[EQUIPMENT_BASES_KEY.get(item.slot, item.slot)]

        current = EquipmentFactory._findCurrentBase(defenseTypes, item.baseTypeName)
        if current is None:
            return False
        oldType, currentData = current
        currentLevel = currentData['minLevel']
        currentClass = currentData.get('requiredClass')

        candidates = [
            (name, data, dType) for dType, tiers in defenseTypes.items() if dType != oldType
            for name, data in tiers.items()
            if data['minLevel'] == currentLevel and data.get('requiredClass') == currentClass
        ]
        if not candidates:
            return False

        weights = [data.get('weight', 100) for _, data, _ in candidates]
        tierName, tierData, newType = random.choices(candidates, weights, k=1)[0]
        item.defenseType = newType
        if isHybrid(newType):
            item.baseDefenseParts = {
                stat: EquipmentFactory.rollRangeValue(rng['defenseMin'], rng['defenseMax'], item.rarity, item.level, halveForES=(stat == 'energy_shield'))
                for stat, rng in tierData['parts'].items()
            }
            item.baseDefenseValue = sum(item.baseDefenseParts.values())
        else:
            item.baseDefenseParts = {}
            item.baseDefenseValue = EquipmentFactory.rollRangeValue(
                tierData['defenseMin'], tierData['defenseMax'], item.rarity, item.level, halveForES=(newType == 'energy_shield')
            )
        item.implicits = EquipmentFactory.rollImplicits(tierData.get('implicits', {}))
        item.baseTypeName = tierName

        EquipmentFactory._convertDefensePrefixes(item)
        return True

    @staticmethod
    def _convertDefensePrefixes(item: Equipment) -> None:
        """swaps every defense prefix the item's base can no longer carry for the same kind (flat or increased) and tier of the base's own defense,
        e.g. Added Armour on a base that became Armour/Evasion turns into Added Armour/Evasion. A conversion that would duplicate a prefix the item has,
        falls back to emptying the slot"""
        for slot in item.prefixSlots:
            affix = slot.affix
            if affix is None or affix.stat not in (*PURE_DEFENSES, *HYBRID_BASES) or affixAllowed(item.defenseType, affix.stat):
                continue
            version = 'added' if affix.isFlat else 'increased'
            held = {other.affix.id.rsplit('_t', 1)[0] for other in item.prefixSlots if other.affix is not None and other is not slot}
            slot.affix = None
            for stat in (item.defenseType,):
                newAffix = None
                for tier in range(affix.tier, 0, -1): # a hybrid may not have as many tiers as the pure defense did
                    newAffix = getTieredAffix(item.slot, 'prefixes', affixId=f'{version}_{stat}_t{tier}')
                    if newAffix is not None:
                        break
                if newAffix is not None and f'{version}_{stat}' not in held: # the same affix at another tier counts as a duplicate
                    newAffix.rollValue()
                    slot.affix = newAffix
                    break

    @staticmethod
    def _rerollAccessoryBase(item: Equipment) -> bool:
        entries = EQUIPMENT_BASES[item.slot]
        if item.baseTypeName not in entries:
            return False
        currentEntry = entries[item.baseTypeName]
        currentLevel = currentEntry['minLevel']
        currentStat = next(iter(item.implicits)) if item.implicits else None
        currentClass = currentEntry.get('requiredClass')

        candidates = [
            (name, data) for name, data in entries.items()
            if data['minLevel'] == currentLevel and next(iter(data['implicits'])) != currentStat
            and data.get('requiredClass') == currentClass
        ]
        if not candidates:
            return False

        weights = [data.get('weight', 100) for _, data in candidates]
        tierName, tierData = random.choices(candidates, weights=weights, k=1)[0]
        item.implicits = EquipmentFactory._rollFamilyImplicits(tierData, next(iter(tierData['implicits'])))
        item.baseTypeName = tierName
        return True
