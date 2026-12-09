import random
from copy import deepcopy
from typing import Dict, List, Optional, Tuple

from ..crafting.destabilisationRune import DESTABILISATION_RUNES
from ..events.bus import bus
from ..events.events import Narration
from ..items.affixes import limitAddedDamage, resolveAffixPoolKey, rollAffix
from ..items.equipment import Equipment, _nextEquipmentId
from ..items.equipmentFactory import EquipmentFactory, RARITY_TIER_BIAS
from ..runeDrops import ALL_RUNES, getRuneObject

# camp currencies a fight can hand out: name -> (camp building, attribute on it, display name)
CAMP_CURRENCIES = {
    'supplies': ('campfire', 'supplies', 'Campfire Supplies'),
    'blueprints': ('forge', 'blueprints', 'Blueprints'),
    'fuel': ('forge', 'fuel', 'Forge Fuel'),
    'tradeVouchers': ('market', 'tradeVouchers', 'Trade Vouchers'),
}

BASE_RETREAT_FRACTION = 0.4

class DungeonDefeat(Exception):
    """raised when the player dies inside a dungeon. Caught by DungeonRun, which ends the run with no loot instead of ending the game"""

def shareOf(count: int, fraction: float) -> int:
    """how many of `count` things a fraction of them is, rounded half up"""
    return min(count, int(count * fraction + 0.5))

# -- equipment treatments. Each works on a single piece and leaves it ready for update() -- #

def _treatableSlots(equipment: Equipment) -> list:
    return [slot for slot in equipment.prefixSlots + equipment.suffixSlots
            if slot.affix is not None and not slot.affix.locked and not slot.affix.soulbound and not slot.affix.isMythic]

def upgradeAffixes(equipment: Equipment, everyAffix: bool = False, tiers: int = 1) -> int:
    """moves a random valid affix up `tiers` tiers, or every valid affix if everyAffix. An affix is valid if a higher tier exists
    and the item is high enough level for it. Returns how many were upgraded"""
    options = []
    for slot in _treatableSlots(equipment):
        upgraded = EquipmentFactory.boostAffixTier(slot.affix, tiers)
        if upgraded is not None and upgraded.levelReq <= equipment.level:
            options.append((slot, upgraded))
    if not options:
        return 0
    chosen = options if everyAffix else [random.choice(options)]
    for slot, upgraded in chosen:
        slot.affix = upgraded
    equipment.update()
    equipment._generateName()
    return len(chosen)

def rollValuesTwice(equipment: Equipment) -> None:
    """same as a Greater Value Randomiser Rune, without the entropy it would cost"""
    for slot in _treatableSlots(equipment):
        slot.affix.baseValue = max(slot.affix.rollValue(), slot.affix.rollValue())
    equipment.update()

def biasAffixesTowards(equipment: Equipment, category: str, weightMultiplier: float, chance: float) -> int:
    """each valid affix outside `category` has `chance` (0-1) to be rerolled, and keeps the new roll only if it landed in the category.
    Returns how many affixes were swapped"""
    poolKey = resolveAffixPoolKey(equipment)
    tierBias = min(1.0, min(0.5, equipment.level / 200) + RARITY_TIER_BIAS.get(equipment.rarity, 0.0))
    allSlots = equipment.prefixSlots + equipment.suffixSlots
    swapped = 0

    for slot in _treatableSlots(equipment):
        if category in slot.affix.categories or random.random() >= chance:
            continue
        others = [other.affix for other in allSlots if other is not slot and other.affix is not None]
        excludedIds = {affix.id.rsplit('_t', 1)[0] for affix in others}
        limitAddedDamage(others, excludedIds)
        rolled = rollAffix(poolKey, slot.kind, equipment.level, equipment.rarity, excludedIds, 'affixes', tierBias,
                           getattr(equipment, 'defenseType', None), noEmpty=True, categoryWeights={category: weightMultiplier})
        if rolled is not None and category in rolled.categories:
            slot.affix = rolled
            swapped += 1

    if swapped:
        equipment.update()
        equipment._generateName()
    return swapped

def destabiliseAndParallel(equipment: Equipment, player) -> List[Equipment]:
    """the same as a real Destabilisation Rune followed by a Parallel Rune, just without spending either. Both copies are unmodifiable.
    The destabilisation outcome is rolled as normal, so it can help or ruin the piece"""
    DESTABILISATION_RUNES['destabilisation'].craft(equipment, player)
    equipment.parallel = True
    twin = deepcopy(equipment)
    twin.id = _nextEquipmentId()
    return [equipment, twin]

def wearDown(equipment: Equipment, percent: float) -> None:
    equipment.durability = max(1, round(equipment.maxDurability * (1 - percent / 100)))

def prepareShopPiece(equipment: Equipment) -> Equipment:
    """the one piece per shop that gets the full treatment: every valid affix a tier up, values rolled twice, entropy back to 0"""
    upgradeAffixes(equipment, everyAffix=True)
    rollValuesTwice(equipment)
    equipment.entropy = 0
    equipment.update()
    return equipment

class DungeonLootPool:
    """Everything a dungeon hands out is held here until the run ends. Nothing in it can be equipped or used until it's paid out,
    and how much of it is paid out depends on how the run ended. Dungeon modifiers and events act on loot as it enters"""
    def __init__(self, game, effects: Dict, level: int):
        self.game = game
        self.effects = effects
        self.level = level
        self.rewardMultiplier = 1 # events can double a fight's rewards for a while, equipment is never included

        self.gold = 0
        self.resources: Dict[str, int] = {}
        self.equipment: List[Equipment] = []
        self.runes: List[Tuple[str, str]] = []
        self.dungeonMaps = []
        self.camp: Dict[str, int] = {}
        self.secured: List[Equipment] = [] # bought from a dungeon shop. Kept when you retreat, lost if you die

    @property
    def isEmpty(self) -> bool:
        return not (self.gold or self.resources or self.equipment or self.runes or self.dungeonMaps or self.camp or self.secured)

    def _announce(self, text: str):
        bus.emit(Narration(f"[dim]{text}[/dim]"))

    # -- adding -- #
    def addGold(self, amount: float) -> int:
        amount = max(0, round(amount * self.rewardMultiplier * (1 + self.effects.get('gold', 0) / 100)))
        self.gold += amount
        if amount:
            self._announce(f"+{amount} Gold added to the haul")
        return amount

    def addResource(self, name: str, amount: float) -> int:
        amount = max(0, round(amount * self.rewardMultiplier * (1 + self.effects.get('resource_gain', 0) / 100)))
        if amount:
            self.resources[name] = self.resources.get(name, 0) + amount
            self._announce(f"+{amount} {name.replace('_', ' ').title()} added to the haul")
        return amount

    def addCamp(self, name: str, amount: int):
        amount = round(amount * self.rewardMultiplier)
        if amount > 0:
            self.camp[name] = self.camp.get(name, 0) + amount

    def addMap(self, dungeonMap):
        self.dungeonMaps.append(dungeonMap)
        self._announce(f"{dungeonMap.styledName} added to the haul")

    def addRune(self, category: str, runeType: str):
        category, runeType = self._attune(category, runeType)
        copies = int(self.rewardMultiplier)
        if random.random() * 100 < self.effects.get('rune_duplicate', 0):
            copies += 1
        for _ in range(copies):
            self.runes.append((category, runeType))
        rune = getRuneObject(category, runeType)
        self._announce(f"{copies}x {rune.name if rune else runeType} added to the haul")

    def _attune(self, category: str, runeType: str) -> Tuple[str, str]:
        """a dropped rune may be swapped for one from a modifier's chosen category"""
        for conversion in self.effects.get('rune_converts', []):
            if conversion['category'] == category or random.random() * 100 >= conversion['chance']:
                continue
            options = [(name, rune) for name, rune in ALL_RUNES[conversion['category']].items()
                       if (rune.minItemLevel or 0) <= self.level and not name.startswith('perfect')]
            if options:
                chosen = random.choices(options, weights=[rune.dropWeight for _, rune in options], k=1)[0][0]
                self._announce(f"A rune was attuned to the {conversion['category'].title()} category")
                return conversion['category'], chosen
        return category, runeType

    def addEquipment(self, equipment: Equipment) -> List[Equipment]:
        """runs a dropped piece through the dungeon's modifiers. Returns whatever ended up in the haul (nothing, one piece, or two)"""
        if random.random() * 100 >= 100 + self.effects.get('equipment_keep', 0):
            self._announce("A piece of equipment was lost to the dungeon")
            return []

        if random.random() * 100 < self.effects.get('loot_affix_upgrade', 0):
            upgradeAffixes(equipment)
        if random.random() * 100 < self.effects.get('loot_refined', 0):
            rollValuesTwice(equipment)
        for affinity in self.effects.get('affinities', []):
            biasAffixesTowards(equipment, affinity['category'], affinity['weight'], affinity['chance'] / 100)
        if self.effects.get('durability_loss', 0):
            wearDown(equipment, self.effects['durability_loss'])

        pieces = [equipment]
        if random.random() * 100 < self.effects.get('equipment_destabilise', 0):
            pieces = destabiliseAndParallel(equipment, self.game.player)

        self.equipment.extend(pieces)
        self._announce(f"{pieces[0].name}{' (and a twin)' if len(pieces) > 1 else ''} added to the haul")
        return pieces

    def addSecured(self, equipment: Equipment):
        self.secured.append(equipment)

    # -- taking away -- #
    def loseGold(self, fraction: float) -> int:
        lost = round(self.gold * fraction)
        self.gold -= lost
        return lost

    # -- showing -- #
    def summary(self) -> str:
        parts = []
        if self.gold:
            parts.append(f"[gold1]{self.gold} Gold[/gold1]")
        if self.resources:
            parts.append(f"{sum(self.resources.values())} Resources")
        if self.equipment:
            parts.append(f"{len(self.equipment)} Equipment")
        if self.runes:
            parts.append(f"{len(self.runes)} Runes")
        if self.dungeonMaps:
            parts.append(f"{len(self.dungeonMaps)} Maps")
        if self.camp:
            parts.append(f"{sum(self.camp.values())} Camp Goods")
        if self.secured:
            parts.append(f"{len(self.secured)} Purchased")
        return ", ".join(parts) if parts else "[dim]Nothing yet[/dim]"

    # -- paying out -- #
    def payOut(self, fraction: float, keepSecured: bool = True):
        """gives the player `fraction` of each loot pool, rolled separately. Equipment, runes and maps are picked at random,
        round(count * fraction) of each. Anything bought from a dungeon shop comes through in full if keepSecured"""
        game = self.game
        player = game.player
        fraction = max(0.0, min(1.0, fraction))

        if self.isEmpty:
            bus.emit(Narration("[dim]There was nothing to take home.[/dim]"))
            return

        bus.emit(Narration(f"\n[gold1 bold]=== Dungeon Haul ({round(fraction * 100)}%) ===[/gold1 bold]"))

        gold = shareOf(self.gold, fraction)
        if gold:
            player.gainGold(gold)

        for name, amount in self.resources.items():
            share = shareOf(amount, fraction)
            if share:
                player.addItem(name, share)

        for key, amount in self.camp.items():
            share = shareOf(amount, fraction)
            if share:
                building, attribute, display = CAMP_CURRENCIES[key]
                target = getattr(game.camp, building)
                setattr(target, attribute, getattr(target, attribute) + share)
                bus.emit(Narration(f"[success]  - Gained {share}x {display}[/success]"))

        runeShare = random.sample(self.runes, shareOf(len(self.runes), fraction))
        for category, runeType in runeShare:
            player.addRune(category, runeType, 1)

        for dungeonMap in random.sample(self.dungeonMaps, shareOf(len(self.dungeonMaps), fraction)):
            player.dungeonMaps.append(dungeonMap)
            bus.emit(Narration(f"[success]  - Gained {dungeonMap.styledName}[/success]"))

        keptEquipment = random.sample(self.equipment, shareOf(len(self.equipment), fraction))
        if keepSecured:
            keptEquipment += self.secured
        for equipment in keptEquipment:
            player.addEquipmentToStorage(equipment)

        lost = len(self.equipment) - shareOf(len(self.equipment), fraction)
        if lost:
            bus.emit(Narration(f"[dim]{lost} piece(s) of equipment couldn't be carried out.[/dim]"))
        self.clear()

    def clear(self):
        self.gold = 0
        self.resources = {}
        self.equipment = []
        self.runes = []
        self.dungeonMaps = []
        self.camp = {}
        self.secured = []
