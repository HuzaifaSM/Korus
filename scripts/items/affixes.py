import json
from typing import Optional, Dict, Set, Any, List
import random
from ..styles import printError, highlightKeywords
from copy import deepcopy
from ..paths import rootPath
from ..stats import STATS, ADDED_DAMAGE_STATS
from .defenses import affixAllowed

MAX_ADDED_DAMAGE_TYPES = 2 # a weapon can carry at most this many different types of added flat damage

def limitAddedDamage(affixes, excludedIds: Set[str]) -> None:
    """Once `affixes` hold the most added-damage types a weapon may have, rules out every other one. Mythic and soulbound affixes don't count."""
    typed = sum(1 for a in affixes if a.stat in ADDED_DAMAGE_STATS and not a.isMythic and not a.soulbound)
    if typed >= MAX_ADDED_DAMAGE_TYPES:
        excludedIds.update(ADDED_DAMAGE_STATS)

def affixPoolKey(slot: str, twoHanded: bool = False, sigilType: Optional[str] = None) -> str:
    if slot == 'weapon' and not twoHanded:
        return 'one_handed'
    if slot == 'sigil':
        return f'sigil_{sigilType or "offensive"}'
    return slot

def resolveAffixPoolKey(item) -> str:
    return affixPoolKey(item.slot, getattr(item, 'twoHanded', False), getattr(item, 'sigilType', None))

class Affix:
    def __init__(self, id: str, name: str, levelReq: int, tier: int, stat: str, slot: str,
                 minVal: float, maxVal: float,
                 isPercent: bool = False, kind: str = "prefix",
                 weight: int = 100, categories: list[str] | None = None, isMythic: bool = False,
                 isGlobal: bool = False, **kwargs):
        self.id = id
        self.name = name
        self.levelReq = levelReq
        self.tier = tier
        self.stat = stat
        self.slot = slot
        self.minVal = minVal
        self.maxVal = maxVal
        self.baseValue = None
        self.mastery = 0
        self.isPercent = isPercent
        self.kind = kind
        self.weight = weight
        self.categories = categories if categories is not None else []
        self.data = kwargs
        self.locked = False
        self.soulbound = False
        self.isMythic = isMythic
        self.isGlobal = isGlobal

    @property
    def isMaxTier(self) -> bool:
        return self.name.startswith('[orange_red1 bold underline]') or self.soulbound or self.isMythic

    def rollValue(self):
        """Sets value of an affix between min and max roll range, also returns value"""
        if self.minVal is None or self.maxVal is None:
            printError(f"Cannot roll value for {self.id} {self.name}: min/max not set.")

        if isinstance(self.minVal, float) or isinstance(self.maxVal, float):
            self.baseValue = round(random.uniform(self.minVal, self.maxVal), 2)
        else:
            self.baseValue = random.randint(int(self.minVal), int(self.maxVal))

        return self.baseValue

    @property
    def value(self):
        if self.baseValue is not None:
            mastery = self.mastery / 100
            if isinstance(self.baseValue, float):
                return round(self.baseValue * (1 + mastery), 2)
            else:
                return round(self.baseValue * (1 + mastery))
        return None

    @property
    def isFlat(self):
        return self.name.startswith('added') or self.name.startswith('flat') or not self.isPercent

    @property
    def isIncreased(self):
        return self.name.startswith('increased') or self.name.startswith('more') or self.isPercent

    def __rich__(self):
        return self.__str__()

    def __str__(self):
        if self.value is not None:
            prefix = "+" if self.value > 0 else ""
            if self.isPercent:
                suffix = "% Global Increased" if self.isGlobal else "% Increased"
            else:
                suffix = ""
            value = self.value
        else:
            prefix = ""
            suffix = ""
            value = f"Range: {self.minVal} - {self.maxVal}"
        statDisplay = STATS.name(self.stat) if self.stat in STATS else self.stat.replace('_', ' ').title()
        lockedStr = ""
        if self.locked:
            lockedStr = "[steel_blue bold underline]LOCKED[/steel_blue bold underline] "
        soulStr = ""
        if self.soulbound:
            soulStr = "[gold3 bold underline]SOULBOUND[/gold3 bold underline] "
        mythicStr = ""
        if self.isMythic:
           mythicStr = "[indian_red bold underline]MYTHIC[/indian_red bold underline] "
        maxTier = f"/{getMaxAffixTier(self.slot, self.kind, self.id)}"
        if maxTier == "/None":
            maxTier = ""
        phrase = STATS.get(self.stat).phrase if self.stat in STATS and self.value is not None else None
        if phrase:
            return highlightKeywords(f"{lockedStr}{soulStr}{mythicStr}{phrase.format(value=value)} | [dim]Tier {self.tier}{maxTier}[/dim]")
        return highlightKeywords(f"{lockedStr}{soulStr}{mythicStr}{prefix}{value}{suffix} {statDisplay} | [dim]Tier {self.tier}{maxTier}[/dim]")

    def _serialise(self):
        return {
            'id': self.id,
            'name': self.name,
            'levelReq': self.levelReq,
            'tier': self.tier,
            'stat': self.stat,
            'slot': self.slot,
            'minVal': self.minVal,
            'maxVal': self.maxVal,
            'baseValue': self.baseValue,
            'mastery': self.mastery,
            'isPercent': self.isPercent,
            'kind': self.kind,
            'weight': self.weight,
            'categories': self.categories,
            'locked': self.locked,
            'soulbound': self.soulbound,
            'isMythic': self.isMythic,
            'isGlobal': self.isGlobal,
            'data': self.data
        }

    @classmethod
    def deserialise(cls, data: Dict[str, Any]):
        if not data.get('soulbound', False):
            affix = cls(
                id=data.get('id', ''),
                name=data.get('name', ''),
                levelReq=data.get('levelReq', 1),
                tier=data.get('tier', int(data.get('id', '',).rsplit('_t', 1)[-1])),
                stat=data.get('stat', ''),
                slot=data.get('slot', ''),
                minVal=data.get('minVal', 0),
                maxVal=data.get('maxVal', 1),
                isPercent=data.get('isPercent', False),
                kind=data.get('kind', 'prefix'),
                weight=data.get('weight', 100),
                categories=data.get('categories', []),
                isGlobal=data.get('isGlobal', False)
            )
        else: # soulbound
            affix = cls(
                id=data.get('id', ''),
                name=data.get('name', ''),
                levelReq=data.get('levelReq', 1),
                tier=0,
                stat=data.get('stat', ''),
                slot=data.get('slot', ''),
                minVal=data.get('minVal', 0),
                maxVal=data.get('maxVal', 1),
                isPercent=data.get('isPercent', False),
                kind=data.get('kind', 'prefix'),
                weight=0,
                categories=data.get('categories', []),
                isGlobal=data.get('isGlobal', False)
            )
        affix.baseValue = data.get('baseValue')
        affix.mastery = data.get('mastery', 0)
        affix.locked = data.get('locked', False)
        affix.soulbound = data.get('soulbound', False)
        affix.data = data.get('data', {})
        return affix

def _createAffixList() -> Dict[str, Dict[str, Affix]] | Dict[str, Affix]:
    with open(rootPath('scripts', 'items', 'data', 'affixes.json'), 'r') as f:
        affixData = json.load(f)
    with open(rootPath('scripts', 'items', 'data', 'marketAffixes.json'), 'r') as f:
        marketAffixData = json.load(f)

    affixPool = {
        'weapon': {'prefixes': {}, 'suffixes': {}},
        'one_handed': {'prefixes': {}, 'suffixes': {}},
        'head': {'prefixes': {}, 'suffixes': {}},
        'chest': {'prefixes': {}, 'suffixes': {}},
        'legs': {'prefixes': {}, 'suffixes': {}},
        'feet': {'prefixes': {}, 'suffixes': {}},
        'ring': {'prefixes': {}, 'suffixes': {}},
        'amulet': {'prefixes': {}, 'suffixes': {}},
        'offhand': {'prefixes': {}, 'suffixes': {}},
        'sigil_offensive': {'prefixes': {}, 'suffixes': {}},
        'sigil_defensive': {'prefixes': {}, 'suffixes': {}},
    }
    marketAffixPool = deepcopy(affixPool)
    maxTiers: Dict[tuple[str, str], int] = {}
    maxMarketTiers = deepcopy(maxTiers)

    JSON_POOL_KEY = {'offhand': 'shield'}

    for equipType in ['weapon', 'one_handed',
                      'head', 'chest', 'legs', 'feet',
                      'ring', 'amulet', 'offhand',
                      'sigil_offensive', 'sigil_defensive'
                      ]:
        jsonPoolKey = JSON_POOL_KEY.get(equipType, equipType)
        if jsonPoolKey not in affixData:
            continue

        for affixType in ['prefixes', 'suffixes']:
            if affixType not in affixData[jsonPoolKey]:
                continue

            for affixId, affixInfo in affixData[jsonPoolKey][affixType].items():
                maxTier = int(max(list(affixInfo['tiers'].keys())))
                if maxTier > 6:
                    topEnd = maxTier - 1
                    highEnd = maxTier - 3
                elif maxTier > 3:
                    topEnd = maxTier - 1
                    highEnd = maxTier - 2
                else:
                    topEnd = maxTier - 1
                    highEnd = 99 # no high end for 1-3 tier items
                maxMarkup = 'orange_red1 bold underline'
                topMarkup = 'dark_orange bold'
                highMarkup = 'orange1'
                for tierId, tierData in affixInfo['tiers'].items():
                    uniqueId = f"{affixId}_t{tierId}"

                    tierId = int(tierId)

                    markup = ""
                    if tierId == maxTier:
                        markup = maxMarkup
                    elif tierId >= topEnd:
                        markup = topMarkup
                    elif tierId >= highEnd:
                        markup = highMarkup

                    if markup != "":
                        name = f"[{markup}]{tierData['name']}[/{markup}]"
                    else:
                        name = tierData['name']

                    affix = Affix(
                        id=uniqueId,
                        name=name,
                        levelReq=tierData['levelReq'],
                        tier=tierId,
                        stat=affixInfo['stat'],
                        slot=equipType,
                        minVal=tierData['min'],
                        maxVal=tierData['max'],
                        isPercent=affixInfo.get('isPercent', False),
                        kind=affixType[:-2], #prefixes => prefix
                        weight=tierData.get('weight', 100),
                        categories=affixInfo['categories'],
                        isGlobal=affixInfo.get('isGlobal', False),
                    )

                    affixPool[equipType][affixType][uniqueId] = affix
                    maxTiers[(equipType, uniqueId.rsplit('_t', 1)[0])] = maxTier

        if jsonPoolKey not in marketAffixData:
            continue

        for affixType in ['prefixes', 'suffixes']:
            if affixType not in marketAffixData[jsonPoolKey]:
                continue

            for mAffixId, mAffixInfo in marketAffixData[jsonPoolKey][affixType].items():
                maxTier = int(max(mAffixInfo['tiers'].keys()))
                topTier = maxTier - 1

                for mTierId, mTierData in mAffixInfo['tiers'].items():
                    uniqueId = f"{mAffixId}_t{mTierId}"
                    mTierId = int(mTierId)

                    if mTierId == maxTier:
                        markup = 'cornsilk1 bold underline'
                    elif mTierId == topTier:
                        markup = 'cornsilk dim bold'
                    else:
                        markup = 'wheat1'

                    name = f"[{markup}]{mTierData['name']}[/{markup}]"

                    affix =Affix(
                        id=uniqueId,
                        name=name,
                        levelReq=mTierData['levelReq'],
                        tier=mTierId,
                        stat=mAffixInfo['stat'],
                        slot=equipType,
                        minVal=mTierData['min'],
                        maxVal=mTierData['max'],
                        isPercent=mAffixInfo.get('isPercent', False),
                        kind=affixType[:-2], #prefixes => prefix
                        weight=mTierData.get('weight', 100),
                        categories=mAffixInfo['categories'],
                        isGlobal=mAffixInfo.get('isGlobal', False),
                    )

                    marketAffixPool[equipType][affixType][uniqueId] = affix
                    maxMarketTiers[(equipType, uniqueId.rsplit('_t', 1)[0])] = maxTier
           
    return affixPool, marketAffixPool, maxTiers, maxMarketTiers

def rollAffix(equipType: str, affixType: str, itemLevel: int, rarity: str,
              excludeIds: Set[str] = None, affixPool: str = 'affixes',
              tierBias: float = 0.0, defenseType: str = None,
              minAffixLevel: int | None = None, noEmpty: bool = False,
              categoryWeights: Optional[Dict[str, float]] = None) -> Optional[Affix]:
    """affixPool = 'affixes' or 'market'. categoryWeights multiplies the weight of any affix carrying one of its categories"""
    from .items import ItemRarity
    baseEmptyChance = {
        ItemRarity.COMMON: 0.4,
        ItemRarity.UNCOMMON: 0.25,
        ItemRarity.RARE: 0.1,
        ItemRarity.EPIC: 0.05,
        ItemRarity.LEGENDARY: 0.02
    }.get(rarity, 0.1)

    if noEmpty:
        baseEmptyChance = 0.0

    levelFactor = max(0.75, 1 - (itemLevel / 100) * 0.25)
    emptyChance = baseEmptyChance * levelFactor
    if random.random() < emptyChance:
        return None

    excludeIds = excludeIds or set()

    pool = AFFIX_POOL if affixPool == 'affixes' else MARKET_AFFIX_POOL

    if equipType not in pool:
        return None

    if affixType == 'prefix':
        affixType = 'prefixes'
    elif affixType == 'suffix':
        affixType = 'suffixes'

    availableAffixes = pool[equipType][affixType]

    minLevelAffix = max(0, min(30, itemLevel - 75)) # min lvl 25 at level 100, min 30 at 105
    if minAffixLevel:
        minLevelAffix = minAffixLevel

    validAffixes = []
    weights = []

    maxTier = max((int(otherId.rsplit('_t', 1)[1]) for otherId in availableAffixes), default=1) if tierBias > 0.0 else 1 # the same for every affix, so worked out once
    maxTier = max(1, maxTier)

    for affixId, affix in availableAffixes.items():
        if minLevelAffix <= affix.levelReq <= itemLevel and affixId not in excludeIds:
            baseId = affix.id.rsplit('_t', 1)[0]
            if baseId not in excludeIds:

                if defenseType and not affixAllowed(defenseType, affix.stat):
                    continue

                validAffixes.append(affix)
                
                baseWeight = affix.weight

                if tierBias > 0.0:
                    tierNum = int(affixId.rsplit('_t', 1)[1])
                    tierRatio = tierNum / maxTier
                    multiplier = 1.0 + (tierBias * tierRatio * 3.0)
                    baseWeight = int(baseWeight * multiplier)

                if categoryWeights:
                    baseWeight *= max((categoryWeights.get(category, 1.0) for category in affix.categories), default=1.0)

                weights.append(baseWeight)

    if not validAffixes:
        return None
    
    chosenAffix = random.choices(validAffixes, weights=weights, k=1)[0]

    rolledAffix = Affix(
        id=chosenAffix.id,
        name=chosenAffix.name,
        levelReq=chosenAffix.levelReq,
        tier=chosenAffix.tier,
        stat=chosenAffix.stat,
        slot=equipType,
        minVal=chosenAffix.minVal,
        maxVal=chosenAffix.maxVal,
        isPercent=chosenAffix.isPercent,
        kind=chosenAffix.kind,
        weight=chosenAffix.weight,
        categories=list(chosenAffix.categories),
        isGlobal=chosenAffix.isGlobal
    )
    rolledAffix.rollValue()

    return rolledAffix

def getAffixById(affixId: str, affixPool: str = 'affixes') -> Optional[Affix]:
    pool = AFFIX_POOL if affixPool == 'affixes' else MARKET_AFFIX_POOL
    for equipType in pool.values():
        for affixType in equipType.values():
            if affixId in affixType:
                return affixType[affixId]

    return None

def getMaxAffixTier(equipType: str, kind: str, affixId: str, affixPool: str = 'affixes') -> Optional[int]:
    pool = AFFIX_POOL if affixPool == 'affixes' else MARKET_AFFIX_POOL    
    affixId = affixId.rsplit('_t', 1)[0]
    if equipType in pool:
        if kind in pool[equipType]:
            highest = 0
            for affix in pool[equipType][kind]:
                if affix.rsplit('_t', 1)[0] == affixId:
                    tier = int(affix.rsplit('_t', 1)[1])
                    if tier > highest:
                        highest = tier
            return highest if highest > 0 else None
    return None

def getTierVariants(item, affix: Affix, affixPool: str = 'affixes') -> List[Affix]:
    pool = AFFIX_POOL if affixPool == 'affixes' else MARKET_AFFIX_POOL
    equipType = affix.slot  # not item.slot - a 1h weapon's affixes live in the 'one_handed' pool
    if equipType not in pool:
        equipType = resolveAffixPoolKey(item) # sigil affixes are keyed per sigil type, e.g. 'sigil_offensive'
    poolType = 'prefixes' if affix.kind == 'prefix' else 'suffixes'
    affixId = affix.id

    candidates = []

    for otherId, otherAffix in pool[equipType][poolType].items():
        if otherId.rsplit('_t', 1)[0] != affixId.rsplit('_t', 1)[0]:
            continue
        if otherAffix.levelReq > item.level:
            continue
        candidates.append(otherAffix)

    return candidates

def getTieredAffix(slot: str, kind: str, info: Optional[List[Affix, str]] =[], affixId: Optional[str] = None, affixPool: str = 'affixes') -> Optional[Affix]:
    """
    kind=prefixes/suffixes\n
    info should be [Affix, tier]\n
    affixId should be exact id to immediately extract from the affix pool e.g. 'added_damage_t4'\n
    affixPool must be 'affixes' or 'market'
    """
    if affixId is None:
        affix = info[0]
        kind = affix.kind
        tier = info[1]
        affixId = affix.id.strip('_t')[0]
        affixId = f'{affixId}_t{tier}'
    if kind == 'prefix':
        kind = 'prefixes'
    elif kind == 'suffix':
        kind = 'suffixes'
    pool = AFFIX_POOL if affixPool == 'affixes' else MARKET_AFFIX_POOL
    newAffix = pool[slot][kind].get(affixId, None)
    return deepcopy(newAffix) if newAffix is not None else None

AFFIX_POOL, MARKET_AFFIX_POOL, MAX_TIERS, MAX_MARKET_TIERS = _createAffixList()
