from .items import Item, ItemRarity, ItemType, RARITY_SERIALS
from .bases import ARMOUR_SLOTS, EQUIPMENT_BASES, RARITY_MULTIPLIERS
from ..stats import STATS, ADDED_DAMAGE_STATS
from .defenses import HYBRID_BASES, PURE_DEFENSES, isHybrid, provides, affixAllowed, expandAffixStat, partValues, parts as defensePartsOf
from ..items.affixes import Affix, limitAddedDamage
from ..styles import printError
from ..events.bus import bus
from ..events.events import Narration
from ..items.mythicAffixes import MythicAffix
from ..difficulty import getActiveDifficulty
from typing import Optional, List, Dict, Any, Tuple
import random
import itertools
from ..migrations import EQUIPMENT
import uuid

_equipmentIdCounter = itertools.count(1)

def _nextEquipmentId() -> int:
    return next(_equipmentIdCounter)

def peekNextEquipmentId() -> int:
    """Returns the next id that would be issued, without consuming it. Used by Game to serialise counter state."""
    global _equipmentIdCounter
    value = next(_equipmentIdCounter)
    _equipmentIdCounter = itertools.count(value)
    return value

def setNextEquipmentId(value: int) -> None:
    """Restores counter state on load so ids stay unique and stable across saves."""
    global _equipmentIdCounter
    _equipmentIdCounter = itertools.count(value)

ENTROPY_RESISTANCE = {
    ItemRarity.COMMON: 0.0,
    ItemRarity.UNCOMMON: 0.05,
    ItemRarity.RARE: 0.125,
    ItemRarity.EPIC: 0.20,
    ItemRarity.LEGENDARY: 0.35,
    ItemRarity.MYTHIC: 0.5,
    ItemRarity.BLANK: 0.0,
}

MAX_PRESERVATIONS = {
    ItemRarity.COMMON: 1,
    ItemRarity.UNCOMMON: 1,
    ItemRarity.RARE: 2,
    ItemRarity.EPIC: 2,
    ItemRarity.LEGENDARY: 3,
    ItemRarity.MYTHIC: 4,
    ItemRarity.BLANK: 0,
}

class AffixSlot:
    def __init__(self, kind: str, affix: Optional[Affix] = None):
        self.kind = kind
        self.affix: Affix | None = None if affix is None else affix

    @property
    def locked(self):
        return self.affix.locked
    
    @property
    def soulbound(self):
        if self.affix is not None:
            return self.affix.soulbound
        return False

    @property
    def isEmpty(self):
        return self.affix is None
    
    def lock(self):
        self.affix.locked = True

    def __rich__(self):
        return self.__str__()

    def __str__(self):
        if self.isEmpty:
            return "[dim]Empty[/dim]"
        if self.locked:
            return f"[steel_blue bold underline]LOCKED[/steel_blue bold underline] {self.affix}"
        return str(self.affix)

    def serialise(self):
        if self.isEmpty:
            return {
                'kind': self.kind,
                'affix': None
            }
        else:
            return {
                'kind': self.kind,
                'affix': self.affix._serialise()
            }

    @classmethod
    def deserialise(cls, slotData):
        kind = slotData['kind']
        affixData = slotData.get('affix', None)
        if affixData is not None:
            affix = Affix.deserialise(affixData)
        else:
            affix = None
        return cls(
            kind=kind,
            affix=affix
        )

# False keeps item.stats / allSlotsFilled / getExcludedIds() frozen until update(), as the crafting runes have always seen them.
# One effect is that a chaos or fusion rune can't re-roll the stat family it just removed. True makes them follow slot changes immediately
LIVE_SLOT_STATS = False

DEFENCE_IMPLICITS = ('armour', 'evasion', 'energy_shield')

def _tidyNumber(value: float):
    """whole numbers lose their decimal point, everything else is kept to 2 places"""
    value = round(value, 2)
    return int(value) if value == int(value) else value

def _formatImplicitLine(stat: str, value, base=None) -> str:
    """the implicit as it stands after the item's affixes. base is the implicit as rolled, shown only when the affixes changed it"""
    line = f"    |-> [cyan]{STATS.formatValue(stat, _tidyNumber(value))} {STATS.name(stat)}[/cyan]"
    if base is not None and _tidyNumber(base) != _tidyNumber(value):
        line += f" [dim](Base: {_tidyNumber(base)})[/dim]"
    return line

class Equipment(Item):
    def __init__(self, slot: str, rarity: ItemRarity = ItemRarity.COMMON,
                 defenses: dict[str, int] = {}, damages: dict[str, Any] = {}, implicits: dict[str, float] = {},
                 prefixes: List[Affix] = None, suffixes: List[Affix] = None, numPrefixes: int = 1, numSuffixes: int = 1,
                 level: int = 1, maxEntropy: float | None = None, baseTypeName: Optional[str] = None):
        itemType = ItemType.EQUIPMENT

        super().__init__("", itemType, rarity)
        self.id = _nextEquipmentId()
        self.feedId = str(uuid.uuid4())
        self.slot = slot  # weapon, offhand, head, chest, legs, feet, ring, amulet, sigil
        self.prefixSlots = [AffixSlot('prefix') for _ in range(numPrefixes)]
        for slot, affix in zip(self.prefixSlots, prefixes or []):
            slot.affix = affix
        self.suffixSlots = [AffixSlot('suffix') for _ in range(numSuffixes)]
        for slot, affix in zip(self.suffixSlots, suffixes or []):
            slot.affix = affix

        self.level = level
        self.defenseType: str = defenses.get('defenseType', None)
        self.defenseValue: int = defenses.get('defenseValue', 0)
        self.baseDefenseValue = defenses.get('baseDefenseValue', 0)
        self.damageShares: Dict[str, float] = {} # damage type -> share of this weapon's damage that is added flat damage of that type
        self.baseDefenseParts: Dict[str, int] = dict(defenses.get('baseDefenseParts', {})) # hybrid bases only: the rolled base of each defense
        self._defenseParts: Dict[str, int] = dict(defenses.get('defenseParts', {}))

        self.damage = damages.get('damage', 0)
        self.baseDamage = damages.get('baseDamage', 0)
        self.damageType = damages.get('damageType', None)
        self.twoHanded: bool = bool(damages.get('twoHanded', False))

        self.implicits: Dict[str, float] = dict(implicits or {})
        self.baseTypeName: Optional[str] = baseTypeName

        self._generateName()

        self.entropy = 0
        self.entropyPreserved = False
        self.numPreserved = 0
        self.maxPreservations = MAX_PRESERVATIONS[rarity]
        self.maxEntropy = maxEntropy if maxEntropy is not None else 1.0
        self.baseEntropyResistance = ENTROPY_RESISTANCE[rarity]
        self.destabilised = False
        self.destabilisedAffixes = []
        self.parallel = False
        self.foresighted = False
        self.mythicAffix: Optional[MythicAffix] = None

        self.blankCuratedHand: Optional[List[Dict]] = None
        self.blankTableKey: Optional[str] = None

        self.foresightResults: Dict[object, dict[str, List[str, AffixSlot] | str]] = {}
        """stores { CraftingItem: { 'pre'/'suf': [ 'slot': <int>, 'affixSlot': <AffixSlot> ], 'message': <str> } } }"""

        self.mastery = 0

        self._statsDirty = True
        self.update()
        self.baseMaxDurability = self.maxDurability
        self.durability = self.maxDurability

    def _ensureStatsCache(self):
        signature = tuple((id(s.affix), s.affix.locked) if s.affix else None for s in self.prefixSlots + self.suffixSlots)
        if not self._statsDirty and (not LIVE_SLOT_STATS or signature == getattr(self, '_cacheSignature', None)):
            return
        prefixes = [s.affix for s in self.prefixSlots if s.affix]
        suffixes = [s.affix for s in self.suffixSlots if s.affix]
        allSlots = self.prefixSlots + self.suffixSlots

        self._prefixesCache = prefixes
        self._suffixesCache = suffixes
        self._statsCache = prefixes + suffixes
        self._allSlotsFilledCache = all(s.affix is not None for s in allSlots)
        self._allSlotsEmptyCache = all(s.affix is None for s in allSlots)
        self._lockedCache = any(affix.locked for affix in self._statsCache)
        self._cacheSignature = signature
        self._statsDirty = False

    @property
    def prefixes(self) -> List[Affix]:
        self._ensureStatsCache()
        return self._prefixesCache

    @property
    def suffixes(self) -> List[Affix]:
        self._ensureStatsCache()
        return self._suffixesCache

    @property
    def stats(self) -> List[Affix]:
        self._ensureStatsCache()
        return self._statsCache

    def affixTotal(self, stat: str) -> float:
        return sum(a.value for a in self.stats if a.stat == stat)

    @property
    def allSlotsFilled(self) -> bool:
        self._ensureStatsCache()
        return self._allSlotsFilledCache

    @property
    def allSlotsEmpty(self) -> bool:
        self._ensureStatsCache()
        return self._allSlotsEmptyCache

    @property
    def locked(self) -> bool:
        self._ensureStatsCache()
        return self._lockedCache

    @property
    def weaponType(self) -> Optional[str]:
        if self.slot != 'weapon' or not self.baseTypeName:
            return None
        handedness = 'two_handed' if self.twoHanded else 'one_handed'
        for wType, tiers in EQUIPMENT_BASES['weapons'][handedness].items():
            if self.baseTypeName in tiers:
                return wType
        return None

    @property
    def sigilType(self) -> Optional[str]:
        if self.slot != 'sigil' or not self.baseTypeName:
            return None
        for category, tiers in EQUIPMENT_BASES['sigil'].items():
            if self.baseTypeName in tiers:
                return category
        return None

    @property
    def soulbound(self) -> bool:
        for slot in self.prefixSlots + self.suffixSlots:
            if slot.soulbound:
                return True
        return False

    @property
    def entropyLocked(self) -> bool:
        return self.entropy >= self.maxEntropy

    @property
    def craftable(self) -> bool:
        return not (
            self.entropyLocked or self.destabilised or self.parallel
        )

    @property
    def preservable(self) -> bool:
        if self.numPreserved >= self.maxPreservations:
            return False
        return True

    @property
    def durabilityPercent(self) -> float:
        return self.durability / self.maxDurability

    def serialise(self):
        temp = EQUIPMENT.stamp(super().serialise())
        temp['id'] = self.id
        temp['feedId'] = self.feedId
        temp['slot'] = self.slot
        temp['prefixSlots'] = [s.serialise() for s in self.prefixSlots]
        temp['suffixSlots'] = [s.serialise() for s in self.suffixSlots]
        temp['level'] = self.level

        temp['durability'] = self.durability
        temp['maxDurability'] = self.maxDurability
        temp['baseMaxDurability'] = self.baseMaxDurability

        temp['mastery'] = self.mastery

        temp['defenseType'] = self.defenseType
        temp['defenseValue'] = self.defenseValue
        temp['baseDefenseValue'] = self.baseDefenseValue
        temp['baseDefenseParts'] = self.baseDefenseParts
        temp['defenseParts'] = self._defenseParts

        temp['damage'] = self.damage
        temp['baseDamage'] = self.baseDamage
        temp['damageType'] = self.damageType
        temp['twoHanded'] = self.twoHanded

        temp['implicits'] = self.implicits
        temp['baseTypeName'] = self.baseTypeName

        temp['entropy'] = self.entropy
        temp['entropyPreserved'] = self.entropyPreserved
        temp['maxEntropy'] = self.maxEntropy
        temp['baseEntropyResistance'] = self.baseEntropyResistance
        temp['entropyResistance'] = self.entropyResistance
        temp['entropyLocked'] = self.entropyLocked
        temp['destabilised'] = self.destabilised
        temp['foresighted'] = self.foresighted
        temp['foresightResults'] = {
            runeName: {
                'prefixes': [
                    {
                        'slot': p['slot'],
                        'affix': p['affix']._serialise()
                    } for p in self.foresightResults[runeName]['prefixes']
                ],
                'suffixes': [
                    {
                        'slot': s['slot'],
                        'affix': s['affix']._serialise()
                    } for s in self.foresightResults[runeName]['suffixes']
                ],
                'message': self.foresightResults[runeName]['message']
            } for runeName in self.foresightResults.keys()
        }
        temp['destabilisedAffixes'] = [
            {
                'name': da.name,
                'stat': da.stat,
                'value': da.value,
                'isPercent': da.isPercent
            } for da in getattr(self, 'destabilisedAffixes', [])
        ]
        temp['mythicAffix'] = self.mythicAffix.serialise() if self.mythicAffix else None
        temp['blankCuratedHand'] = self.blankCuratedHand
        temp['blankTableKey'] = self.blankTableKey

        return temp

    @classmethod
    def deserialise(cls, data):
        EQUIPMENT.upgrade(data)
        prefixes = []
        prefixSlots = []
        for slotData in data.get('prefixSlots', []):
            if slotData:
                slot = AffixSlot.deserialise(slotData)
                if slot.affix is not None:
                    prefixes.append(slot.affix)
            prefixSlots.append(slot)
        suffixes = []
        suffixSlots = []
        for slotData in data.get('suffixSlots', []):
            if slotData:
                slot = AffixSlot.deserialise(slotData)
                if slot.affix is not None:
                    suffixes.append(slot.affix)
            suffixSlots.append(slot)
        
        e = cls(
            data.get('slot'),
            RARITY_SERIALS[data.get('rarity', 'common')],
            {
                'defenseType': data.get('defenseType', None),
                'defenseValue': data.get('defenseValue', 0),
                'baseDefenseValue': data.get('baseDefenseValue', 0),
                'baseDefenseParts': data.get('baseDefenseParts', {}),
                'defenseParts': data.get('defenseParts', {}),
            },
            {
                'damage': data.get('damage', 0),
                'baseDamage': data.get('baseDamage', 0),
                'damageType': data.get('damageType', None),
                'twoHanded': data.get('twoHanded', False)
            },
            data.get('implicits', {}),
            prefixes,
            suffixes,
            len(prefixSlots), len(suffixSlots),
            data.get('level', 1),
            baseTypeName=data.get('baseTypeName', None)
        )
        i = super().deserialise(data)

        if data.get('id') is not None:
            e.id = data['id']  # old saves without an id keep the fresh one __init__ assigned
        if data.get('feedId') is not None:
            e.feedId = data['feedId']

        e.prefixSlots = prefixSlots
        e.suffixSlots = suffixSlots

        e.name = i.name
        e.itemType = i.itemType
        e.value = i.value
        e.rarity = i.rarity
        e.stackable = i.stackable or False
        e.maxStack  = i.maxStack or 1

        e.mastery = data.get('mastery', 0)
        e.entropy = data.get('entropy', 0)
        e.entropyPreserved = data.get('entropyPreserved', False)
        e.maxEntropy = data.get('maxEntropy', 1.0)
        e.baseEntropyResistance = data.get('baseEntropyResistance', ENTROPY_RESISTANCE[e.rarity])
        e.entropyResistance = data.get('entropyResistance', e.baseEntropyResistance)
        e.foresighted = data.get('foresighted', False)
        e.foresightResults = {}
        for runeName, forData in data.get('foresightResults', {}).items():
            e.foresightResults[runeName] = {
                'prefixes': [
                    {
                        'slot': p['slot'],
                        'affix': Affix.deserialise(p['affix'])
                    } for p in forData['prefixes']
                ],
                'suffixes': [
                    {
                        'slot': s['slot'],
                        'affix': Affix.deserialise(s['affix'])
                    } for s in forData['suffixes']
                ],
                'message': forData['message']
            }
        e.destabilised = data.get('destabilised', False)
        from scripts.crafting.destabilisationRune import DestabilisedAffix
        e.destabilisedAffixes = []
        for daData in data.get('destabilisedAffixes', []):
            da = DestabilisedAffix(
                name=daData['name'],
                stat=daData['stat'],
                value=daData['value'],
                isPercent=daData['isPercent']
            )
            e.destabilisedAffixes.append(da)

        mythicAffixData = data.get('mythicAffix')
        e.mythicAffix = MythicAffix.deserialise(mythicAffixData) if mythicAffixData else None
        e.blankCuratedHand = data.get('blankCuratedHand', None)
        e.blankTableKey = data.get('blankTableKey', None)

        e.update()
        e.maxDurability = data.get('maxDurability', e.maxDurability)
        if 'baseMaxDurability' in data:
            e.baseMaxDurability = data['baseMaxDurability']
        else:
            flat = sum(a.value for a in e.suffixes if a.stat == 'durability' and a.isFlat)
            increased = sum(a.value / 100 for a in e.suffixes if a.stat == 'durability' and a.isIncreased and not a.isFlat)
            e.baseMaxDurability = round(e.maxDurability / (1 + increased)) - flat
        e.durability = data.get('durability', e.maxDurability)

        return e

    def calculateValue(self) -> int:
        from .affixes import getMaxAffixTier

        def affixScore(affix):
            if affix.soulbound or affix.isMythic:
                return 900  # fixed unique lines aren't drawn from a weighted pool, so weight isn't meaningful
            kind = 'prefixes' if affix.kind == 'prefix' else 'suffixes'
            maxTier = (getMaxAffixTier(affix.slot, kind, affix.id, affixPool='affixes')
                       or getMaxAffixTier(affix.slot, kind, affix.id, affixPool='market')
                       or affix.tier)
            tierFraction = affix.tier / maxTier if maxTier else 1.0
            rarityScore = 1000 / max(20, affix.weight)  # rarer roll (lower weight) = worth more
            return 12 * (1 + tierFraction) * rarityScore

        affixes = self.prefixes + self.suffixes
        value = 40 + self.level * 6
        value += sum(affixScore(a) for a in affixes)
        if self.mythicAffix:
            value += 1500
        value = int(value * (1 + self.mastery / 100 * 0.5))
        value = int(value * RARITY_MULTIPLIERS[self.rarity])

        self.value = max(1, value)

    def __rich__(self):
        return self.__str__()

    def __str__(self):
        stat_string = ""
        if len(self.prefixSlots) > 0:
            stat_string += "[bold dim] === PREFIXES ===[/bold dim]\n"
            for slot in self.prefixSlots:
                if slot.isEmpty:
                    stat_string += "    |-> [-] EMPTY PREFIX\n"
                else:
                    stat_string += f"    |-> {slot.affix}\n"
        if len(self.suffixSlots) > 0:
            stat_string += "[bold dim] === SUFFIXES ===[/bold dim]\n"
            for slot in self.suffixSlots:
                if slot.isEmpty:
                    stat_string += "    |-> [-] EMPTY SUFFIX\n"
                else:
                    stat_string += f"    |-> {slot.affix}\n"
        corruptedString = ""
        if hasattr(self, 'destabilisedAffixes') and len(self.destabilisedAffixes) > 0:
            corruptedString += "[bold dim dark_red] === DESTABILISED ===[/bold dim dark_red]\n"
            for da in self.destabilisedAffixes:
                corruptedString += f"    |-> {da}\n"
        defenseString = ""
        if self.defenseType and self.defenseValue:
            if isHybrid(self.defenseType):
                for part, value in self.defenseParts.items():
                    partName = part.replace('energy_shield', 'Energy Shield').title()
                    defenseString += f"\n[cyan]{partName}:[/cyan] {value} (Base: {self.baseDefenseParts.get(part, 0)})"
            else:
                defenseFormatted = self.defenseType.replace('energy_shield', 'Energy Shield').title()
                defenseString = f"\n[cyan]{defenseFormatted}:[/cyan] {self.defenseValue} (Base: {self.baseDefenseValue})"
        damageString = ""
        if self.damage:
            typeStr = ""
            if self.damageType is not None:
                dType = self.damageType
                typeStr = f" | [cyan]Damage Type:[/cyan] [{dType}]{dType.title()}[/{dType}]"
            damageString = f"\n[cyan]Damage:[/cyan] {self.damage} (Base: {self.baseDamage}){typeStr}"
        implicitString = ""
        shownImplicits = self.shownImplicits()
        if shownImplicits:
            implicitLines = "\n".join(
                _formatImplicitLine(stat, value, self.implicits[stat]) for stat, value in shownImplicits.items()
            )
            implicitString = f"\n[bold dim] === IMPLICITS ===[/bold dim]\n{implicitLines}"
        mythicAffixString = ""
        if self.mythicAffix:
            mythicLines = "\n".join(f"    |-> {line}" for line in self.mythicAffix.description.split("\n"))
            mythicAffixString = f"\n[mythic] === MYTHIC: {self.mythicAffix.name} ===[/mythic]\n{mythicLines}"
        entropyString = f"\n[red3 bold]Entropy:[/red3 bold] {self.entropy} / {self.maxEntropy} | [hot_pink]Entropy Resistance:[/hot_pink] {round(self.entropyResistance * 100)}%"
        if self.numPreserved > 0:
            if self.preservable:
                entropyString += f" | [spring_green3 bold]Preservation Uses Remaining:[/spring_green3 bold] {self.maxPreservations - self.numPreserved}"
            else:
                entropyString += " | [dim green]Out of Preservations[/dim green]"
        if self.entropyLocked:
            entropyString += " | [red3 bold]ENTROPY LOCKED[/red3 bold]"
        if self.entropyPreserved:
            entropyString += " | [spring_green3 bold]Entropy Preserved[/spring_green3 bold]"
        destabilisedString = ""
        if self.destabilised:
            destabilisedString = '[dark_red bold underline]DESTABILISED[/dark_red bold underline] | '
        parStr = ""
        if self.parallel:
            parStr = " [misty_rose3 bold underline]Parallel Item[/misty_rose3 bold underline] | "
        masteryString = f" | [gold1]Mastery:[/gold1] {self.mastery}%"
        slotStr = f' | [dim]{self.slot.title()}'
        if self.slot == 'weapon':
            if self.twoHanded:
                slotStr += ' (Two-Handed)'
            else:
                slotStr += ' (One-Handed)'
        return f"{destabilisedString}{parStr}{self.name}{slotStr}\n[bold]Durability:[/bold] {self.durability} / {self.maxDurability}{masteryString}{entropyString}{damageString}{defenseString}{implicitString}{mythicAffixString}\n{stat_string}{corruptedString}"

    def calculateMaxDurability(self):
        if hasattr(self, 'maxDurability') and hasattr(self, 'durability'):
            if self.maxDurability == float('inf') or self.durability == float('inf'):
                return
        durabilityValues = {
            ItemRarity.COMMON: 50,
            ItemRarity.UNCOMMON: 100,
            ItemRarity.RARE: 200,
            ItemRarity.EPIC: 400,
            ItemRarity.LEGENDARY: 800,
            ItemRarity.MYTHIC: 1100,
            ItemRarity.BLANK: 1100,
        }
        if not hasattr(self, 'baseMaxDurability'):
            baseDurability = durabilityValues[self.rarity] + (self.level * (random.randint(1, 5)))
        else:
            baseDurability = self.baseMaxDurability

        added = 0
        increased = 0
        for affix in self.suffixes: #suffix increases durability
            if affix.stat == 'durability':
                if affix.isFlat:
                    added += affix.value
                elif affix.isIncreased:
                    increased += affix.value / 100

        durability = round((baseDurability + added) * (1 + increased))

        self.maxDurability = durability
        if hasattr(self, 'durability'):
            self.durability = min(self.durability, self.maxDurability)

    @property
    def maxMastery(self) -> float:
        """Base cap is 20%, extended by a mythic mastery_bonus line if present. Hard-capped at 40%."""
        cap = 20
        if self.mythicAffix:
            for line in self.mythicAffix.lines:
                if line.effect == 'mastery_bonus':
                    cap += line.values.get('x', 0)
        return min(40, cap)

    def gainMastery(self, amount: int):
        cap = self.maxMastery
        if self.mastery >= cap:
            return
        maxGain = cap - self.mastery
        gained = amount
        if amount > maxGain:
            gained = maxGain
        if gained > 0:
            self.mastery += gained
            bus.emit(Narration(f"[bold][gold1]Gained {gained}% Mastery[/gold1] on {self.name}. New Amount: [gold1]{self.mastery} / {cap}[/gold1][/bold]"))
            self.update()
        else:
            self.mastery += gained
            bus.emit(Narration(f"[bold][red1]Lost {abs(gained)}%[/red1] [gold1]Mastery[/gold1] on {self.name}. New Amount: [gold1]{self.mastery} / {cap}[/gold1][/bold]"))

    def applyMastery(self):
        for slot in self.prefixSlots + self.suffixSlots:
            if slot.affix is not None:
                slot.affix.mastery  = self.mastery
        if self.mythicAffix:
            for line in self.mythicAffix.lines:
                line.mastery = self.mastery

    def getExcludedIds(self) -> List[List]:
        """Returns [excludedPrefixes, excludedSuffixes] as two separate variables"""
        excludedPre = set()
        excludedSuf = set()

        if hasattr(self, 'defenseType') and self.defenseValue > 0:
            for hybrid in HYBRID_BASES: # a hybrid affix only rolls on the hybrid base that names it
                if not affixAllowed(self.defenseType, hybrid):
                    excludedPre.add(f'added_{hybrid}')
                    excludedPre.add(f'increased_{hybrid}')
            if isHybrid(self.defenseType):
                for pure in PURE_DEFENSES: # a hybrid base rolls only its own hybrid affix
                    excludedPre.add(f'added_{pure}')
                    excludedPre.add(f'increased_{pure}')
            elif self.defenseType == 'armour':
                excludedPre.add('added_evasion')
                excludedPre.add('increased_evasion')
                excludedPre.add('added_energy_shield')
                excludedPre.add('increased_energy_shield')
            elif self.defenseType == 'evasion':
                excludedPre.add('added_armour')
                excludedPre.add('increased_armour')
                excludedPre.add('added_energy_shield')
                excludedPre.add('increased_energy_shield')
            else:
                excludedPre.add('added_armour')
                excludedPre.add('increased_armour')
                excludedPre.add('added_energy_shield')
                excludedPre.add('increased_energy_shield')

        for affix in self.prefixes:
            baseId = affix.id.rsplit('_t', 1)[0]
            excludedPre.add(baseId)
        for affix in self.suffixes:
            baseId = affix.id.rsplit('_t', 1)[0]
            excludedSuf.add(baseId)

        limitAddedDamage(self.prefixes + self.suffixes, excludedPre)

        if self.rarity == ItemRarity.BLANK: # entropy 100% dead stat on blank items
            for entropyId in ('added_entropy', 'increased_entropy', 'entropy_resistance'):
                excludedPre.add(entropyId)
                excludedSuf.add(entropyId)

        return excludedPre, excludedSuf

    def update(self):
        self._statsDirty = True
        self._applyMythicDamageTypeLock()
        self.applyMastery()
        self.recalculateDamage()
        self.recalculateDefenses()
        self.calculateMaxDurability()
        self.calculateEntropyResistance()
        self.calculateTotalEntropy()
        self.calculateValue()
        self._updatedSignature = self._stateSignature()

    def _stateSignature(self):
        slots = tuple(
            (id(s.affix), s.affix.tier, s.affix.value, s.affix.locked) if s.affix else None
            for s in self.prefixSlots + self.suffixSlots
        )
        implicits = repr(sorted(self.implicits.items(), key=lambda kv: kv[0]))
        return (slots, len(self.prefixSlots), id(self.mythicAffix), self.level, self.mastery, self.rarity,
                self.numPreserved, len(self.destabilisedAffixes), implicits, self.damageType, self.defenseType)

    @property
    def stale(self) -> bool:
        return getattr(self, '_updatedSignature', None) != self._stateSignature()

    def refreshIfStale(self) -> bool:
        """Runs update() and renames the item if anything update() depends on changed since it last ran. Returns True if it did"""
        if not self.stale:
            return False
        self.update()
        self._generateName()
        return True

    def _slotsOfKind(self, kind: Optional[str]) -> List[AffixSlot]:
        if kind == 'prefix':
            return self.prefixSlots
        if kind == 'suffix':
            return self.suffixSlots
        return self.prefixSlots + self.suffixSlots

    def emptySlots(self, kind: Optional[str] = None) -> List[AffixSlot]:
        return [s for s in self._slotsOfKind(kind) if s.isEmpty]

    def filledSlots(self, kind: Optional[str] = None, unlocked: bool = False) -> List[AffixSlot]:
        return [s for s in self._slotsOfKind(kind) if not s.isEmpty and not (unlocked and s.locked)]

    def _applyMythicDamageTypeLock(self):
        if not self.mythicAffix or self.slot != 'weapon':
            return
        for line in self.mythicAffix.lines:
            if line.effect == 'damage_type_double':
                forcedType = line.meta.get('damage_type')
                if forcedType:
                    self.damageType = forcedType

    def _mythicScalingBonus(self, stat: str) -> float:
        if not self.mythicAffix:
            return 0
        bonus = 0
        for line in self.mythicAffix.lines:
            if line.effect == 'scale_with_item_level' and line.meta.get('stat') == stat:
                cappedLevel = min(self.level, line.meta.get('cap', self.level))
                bonus += cappedLevel * line.values.get('x', 0)
        return bonus

    @property
    def defenseParts(self) -> Dict[str, int]:
        """The value of each defense this item provides: one entry for a pure base, two for a hybrid"""
        if isHybrid(self.defenseType):
            return self._defenseParts
        return {self.defenseType: self.defenseValue} if self.defenseType else {}

    def _recalculateHybridDefenses(self):
        flat: Dict[str, float] = {}
        increased: Dict[str, float] = {}
        for affix in self.prefixes + self.destabilisedAffixes:
            for stat in expandAffixStat(affix.stat):
                if provides(self.defenseType, stat):
                    if affix.isFlat:
                        flat[stat] = flat.get(stat, 0) + affix.value
                    elif affix.isIncreased:
                        increased[stat] = increased.get(stat, 0) + affix.value / 100
        for stat in defensePartsOf(self.defenseType):
            flat[stat] = flat.get(stat, 0) + self._mythicScalingBonus(stat)
        self._defenseParts = partValues(self.defenseType, self.baseDefenseParts, flat, increased, 1 + (self.mastery / 100))
        self.defenseValue = sum(self._defenseParts.values())
        self.baseDefenseValue = sum(self.baseDefenseParts.values())

    def recalculateDefenses(self):
        if isHybrid(self.defenseType):
            self._recalculateHybridDefenses()
            return
        flat = 0
        increased = 0
        mastery = 1 + (self.mastery / 100)

        for affix in self.prefixes + self.destabilisedAffixes:
            if affix.stat == self.defenseType:
                if affix.isFlat:
                    flat += affix.value
                elif affix.isIncreased:
                    increased += affix.value / 100

        flat += self._mythicScalingBonus(self.defenseType)

        self.defenseValue = int(((self.baseDefenseValue + flat) * (1 + increased)) * mastery)

    def recalculateDamage(self):
        flat = 0
        increased = 0
        mastery = 1 + (self.mastery / 100)
        typed: Dict[str, float] = {}

        for affix in self.prefixes + self.destabilisedAffixes:
            if affix.stat == 'damage':
                if affix.isFlat:
                    flat += affix.value
                elif affix.isIncreased:
                    increased += affix.value / 100
            elif affix.stat in ADDED_DAMAGE_STATS:
                flat += affix.value
                damageType = ADDED_DAMAGE_STATS[affix.stat]
                typed[damageType] = typed.get(damageType, 0) + affix.value

        flat += self._mythicScalingBonus('damage')

        self.damage = int(((self.baseDamage + flat) * (1 + increased)) * mastery)
        flatTotal = self.baseDamage + flat
        self.damageShares = {damageType: amount / flatTotal for damageType, amount in typed.items()} if flatTotal > 0 else {}

    def calculateTotalEntropy(self):
        if self.rarity == ItemRarity.BLANK:
            self.addEntropy(0)
            return
        flat = 0
        increased = 0
        for affix in self.prefixes + self.suffixes:
            if affix.stat == 'entropy':
                if affix.isFlat:
                    flat += affix.value
                elif affix.isIncreased:
                    increased += affix.value / 100

        self.maxEntropy = round((1.0 + flat) * (1 + increased), 4)
        self.addEntropy(0)

    def calculateEntropyResistance(self):
        flat = 0
        for affix in self.prefixes + self.suffixes:
            if affix.stat == 'entropy_resistance':
                if affix.isFlat:
                    flat += affix.value / 100

        self.entropyResistance = min(round(self.baseEntropyResistance + flat, 2), 0.75)
        if self.soulbound:
            self.entropyResistance -= 0.15 #15% resistance reduction from soulbound
        if self.numPreserved > 0:
            self.entropyResistance -= 0.1 * self.numPreserved #10% resistance reduction per preservation rune used

    def _generateName(self):
        if self.rarity == ItemRarity.BLANK and getattr(self, 'blankCuratedHand', None) is None:
            # unrevealed - just the base item name (e.g. "Axe"), no rarity/affix naming yet
            self.name = f"[blank]{self.baseTypeName or self.slot.title()}[/blank]"
            return

        typePrefixes = {
            'physical': 'Brutal',
            'fire': 'Blazing',
            'cold': 'Frozen',
            'lightning': 'Storming',
            'dark': 'Corrupt',
            'holy': 'Radiant',
            'arcane': 'Mystic',
            'earth': 'Stone',
            'chaos': 'Chaotic',
            'ethereal': 'Phasing',
            'psychic': 'Imaginary'
        }

        prefixAffixes: List[Affix] = []
        for slot in self.prefixSlots:
            if slot.affix:
                prefixAffixes.append(slot.affix)
        suffixAffixes: List[Affix] = []
        for slot in self.suffixSlots:
            if slot.affix:
                suffixAffixes.append(slot.affix)

        prefix = ""
        if len(prefixAffixes) > 0:
            highestPrefixAffix = max(prefixAffixes, key=lambda a: a.tier)
            prefix = f"{highestPrefixAffix.name} "
        suffix = ""
        if len(suffixAffixes) > 0:
            highestSuffixAffix = max(suffixAffixes, key=lambda a: a.tier)
            suffix = f" {highestSuffixAffix.name}"

        if hasattr(self, 'destabilisedAffixes') and len(self.destabilisedAffixes) > 0:
            affix = random.choice(self.destabilisedAffixes)
            afName = affix.name
            if 'of' in afName:
                suffix = f' {afName}'
            else:
                prefix = f'{afName} '

        if self.soulbound:
            affix = [s.affix for s in self.prefixSlots + self.suffixSlots if s.soulbound][0]
            afName = f'[gold3 bold]{affix.name}[/gold3 bold]'
            if affix.kind == 'prefix':
                prefix = f'{afName} '
            else:
                suffix = afName

        if getattr(self, 'mythicAffix', None):
            afName = f'[plum4 bold]{self.mythicAffix.name}[/plum4 bold]'
            if self.mythicAffix.kind == 'prefix':
                prefix = f'{afName} '
            else:
                suffix = f' {afName}'

        damage = ""
        if hasattr(self, 'damageType'):
            if self.damageType:
                damage = f"{typePrefixes[self.damageType]} "
        
        slot = f"{self.baseTypeName}" if getattr(self, 'baseTypeName', None) else f" {self.slot.title()}"

        name = f"[{self.rarity.value}]{prefix}{damage}{slot}{suffix}[/{self.rarity.value}]"
        self.name = name

    def compareTo(self, other: Optional['Equipment']) -> str:
        """'Other' is the new equipment piece, self is the current equipment piece"""
        if self.slot != other.slot:
            return f"[error][bold]ERROR:[/bold] Selected items do not have the same base types.[/error]"

        def diff(newStat, oldStat) -> tuple[int, str, str]:
            change = round(newStat - oldStat, 2)
            symbol = "[+]" if change > 0 else "[-]"
            colour = "success" if change > 0 else "error"
            return change, symbol, colour

        if not other:
            return f"\nNEW: {self.name}\n"
        comparison = ""
        comparison += f"\n [cyan bold]Current:[/cyan bold] {other.name}\n"
        comparison += f"\n [gold1 bold]New:[/gold1 bold] {self.name}\n"
        comparison += "\n[bold yellow3]Changes:[/bold yellow3]"
        # compare each stat
        oldStats = other.stats.copy()
        oldImp = other.shownImplicits()
        newStats = self.stats.copy()
        newImp = self.shownImplicits()

        if self.slot in ARMOUR_SLOTS:
            newDef = self.defenseValue
            oldDef = other.defenseValue
            change, symbol, colour = diff(newDef, oldDef)
            if other.defenseType == self.defenseType:
                dType = self.defenseType.replace('_', ' ').title()
                comparison += f"\n[{colour}]{symbol} {change} {dType}[/{colour}]"
            else: # different defense types
                nType = self.defenseType.replace('_', ' ').title()
                oType = other.defenseType.replace('_', ' ').title()
                comparison += f"\n[success] [+] {self.defenseValue} {nType}[/success] | [error] [-] {other.defenseValue} {oType}[/error]"

        elif self.slot == 'weapon':
            change, symbol, colour = diff(self.damage, other.damage)
            comparison += f"\n[{colour}] {symbol} {change} Damage[/{colour}]"

        newStats = [a for a in newStats if a.stat not in ['damage', 'armour', 'energy_shield', 'evasion']]
        newImp = {i: v for i, v in newImp.items() if i not in [['damage', 'armour', 'energy_shield', 'evasion']]}
        oldStats = [a for a in oldStats if a.stat not in ['damage', 'armour', 'energy_shield', 'evasion']]
        oldImp = {i: v for i, v in oldImp.items() if i not in [['damage', 'armour', 'energy_shield', 'evasion']]}

        if len(newStats) > 0:
            comparison += "\n[bold green3 underline]Gains:[/bold green3 underline]"
            newStats = {a.stat.replace('_', ' ').title(): a.value for a in newStats
                        if not ((self.slot == 'weapon' and a.stat == 'damage')
                        or (self.slot in ARMOUR_SLOTS and a.stat in ['armour', 'evasion', 'energy_shield'] and not a.isGlobal))
                        }
            for k, v in newStats.items(): # k = stat, v = value
                comparison += f"\n[success] [+] {v} {k}[/success]"
        if len(newImp) > 0:
            comparison += "\n[bold green3 underline]Implicits:[/bold green3 underline]"
            newImps = {i.replace('_', ' ').title(): v for i, v in newImp.items()
                        if not ((self.slot == 'weapon' and i == 'damage')
                        or (self.slot in ARMOUR_SLOTS and i in ['armour', 'evasion', 'energy_shield']))
                        }
            for k, v in newImps.items(): # k = implicit, v = value
                comparison += f"\n[success] [+] {v} {k}[/success]"
        bus.emit(Narration(""))
        if len(oldStats) > 0:
            comparison += "\n[bold red3 underline]Losses:[/bold red3 underline]"
            oldStats = {a.stat.replace('_', ' ').title(): a.value for a in oldStats
                        if not ((self.slot == 'weapon' and a.stat == 'damage')
                        or (self.slot in ARMOUR_SLOTS and a.stat in ['armour', 'evasion', 'energy_shield'] and not a.isGlobal))
                        }
            for k, v in oldStats.items():
                comparison += f"\n[error] [-] {v} {k}[/error]"
        if len(oldImp) > 0:
            comparison += "\n[bold red3 underline]Implicits:[/bold red3 underline]"
            oldImps = {i.replace('_', ' ').title(): v for i, v in oldImp.items()
                        if not ((self.slot == 'weapon' and i == 'damage')
                        or (self.slot in ARMOUR_SLOTS and i in ['armour', 'evasion', 'energy_shield']))
                        }
            for k, v in oldImps.items():
                comparison += f"\n[error] [-] {v} {k}[/error]"

        return comparison

    def takeDamage(self, amount: int):
        durabilityLoss = max(1, amount // 10) #1 durability loss per 10 damage
        self.durability = max(0, self.durability - durabilityLoss)
        if self.durability <= 0:
            bus.emit(Narration(f"  - {self.name} is broken and needs repair."))

    def repair(self, amount: int = None):
        if amount is None:
            self.durability = self.maxDurability
        else:
            self.durability = min(self.durability + amount, self.maxDurability)
        self.maxDurability = int(self.maxDurability)
        self.durability = int(self.durability)

    def getStatBonuses(self, stat: str) -> Tuple[int, float, float]:
        totalBonus = self.implicits.get(stat, 0)
        totalIncrease = 0
        globalIncrease = 0

        for affix in self.stats:
            if affix.stat == stat:
                if affix.isGlobal and affix.isPercent and affix.stat in (stat, 'defenses'):
                    globalIncrease += affix.value / 100
                elif affix.stat and affix.isFlat:
                    totalBonus += affix.value
                elif affix.stat and affix.isPercent:
                    totalIncrease += affix.value / 100

        if stat not in ('damage', self.defenseType):
            totalBonus += self._mythicScalingBonus(stat)

        return totalBonus, totalIncrease, globalIncrease

    def effectiveImplicits(self) -> Dict[str, float]:
        """Every implicit as it stands once this item's own affixes are counted: flat additions to the stat are added in, then increases are applied,
        the same way the stat reaches the player. The rolled values stay in self.implicits, this is for display and for defences"""
        effective: Dict[str, float] = {}
        for stat, base in self.implicits.items():
            if stat in DEFENCE_IMPLICITS: # flat armour/evasion/energy shield belongs to the base defence, so only increases count here
                increase = sum(a.value / 100 for a in self.stats if a.isPercent and not a.isGlobal and stat in expandAffixStat(a.stat))
                effective[stat] = base * (1 + increase)
            else:
                flat, increase, _ = self.getStatBonuses(stat)
                effective[stat] = flat * (1 + increase)
        return effective

    def shownImplicits(self) -> Dict[str, float]:
        """effectiveImplicits without the ones another line already covers: a weapon's damage implicit is folded into its Damage"""
        shown = {}
        for stat, value in self.effectiveImplicits().items():
            if self.slot == 'weapon' and stat == 'damage':
                continue
            wholeStat = float(self.implicits[stat]).is_integer() and stat not in ('crit_chance', 'crit_multi') # the player's stats from these are whole numbers too
            shown[stat] = round(value) if wholeStat else value
        return shown

    def getDamageType(self) -> str | bool:
        return self.damageType

    def addEntropy(self, amount: float = 0.0):
        if self.entropyPreserved and amount > 0:
            bus.emit(Narration('[green1]Your Preservation Rune prevents your item from gaining entropy![/green1]'))
            self.entropyPreserved = False
            amount = 0
        if amount > 0:
            amount *= getActiveDifficulty().getEntropyMultiplier()
        amount = round(amount, 4)
        self.calculateEntropyResistance()
        resistance = self.entropyResistance
        effective = amount * (1 - resistance)
        self.entropy = min(self.maxEntropy, round(self.entropy + effective, 4))
        if effective > 0:
            printError(f"\n{self.name} gained {effective} entropy! Current Entropy: {self.entropy} / {self.maxEntropy}\n")
        if self.entropyLocked:
            printError(f"\n{self.name} has become too unstable! It is no longer modifiable. (Entropy Locked)\n")
