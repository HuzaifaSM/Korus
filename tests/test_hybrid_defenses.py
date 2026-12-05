"""Hybrid defense bases and the hybrid affixes that roll on them"""
import random
import pytest

from scripts.styles import console
from scripts.items import defenses
from scripts.items.affixes import getTieredAffix
from scripts.items.equipment import Equipment
from scripts.items.equipmentFactory import EquipmentFactory
from scripts.items.items import ItemRarity
from scripts.player_classes.warrior import Warrior

SLOTS = ['head', 'chest', 'legs', 'feet', 'offhand']

@pytest.fixture(autouse=True)
def _quiet(monkeypatch):
    monkeypatch.setattr(console, "input", lambda *args, **kwargs: "")
    monkeypatch.setattr(console, "print", lambda *args, **kwargs: None)

@pytest.fixture
def allHybrid(monkeypatch):
    monkeypatch.setattr('scripts.items.equipmentFactory.HYBRID_BASE_CHANCE', 1.0)

def _make(slot='chest', level=60, rarity=ItemRarity.RARE):
    return EquipmentFactory.create(level, slot, rarity, 'Warrior', None)

# -- the rules -- #

def test_parts_and_providing():
    assert defenses.parts('armour') == ('armour',) and defenses.parts(None) == ()
    assert defenses.parts('armour_evasion') == ('armour', 'evasion')
    assert defenses.provides('armour_energy_shield', 'energy_shield') and not defenses.provides('armour_energy_shield', 'evasion')

def test_affix_eligibility():
    assert defenses.affixAllowed('armour', 'armour') and not defenses.affixAllowed('armour', 'evasion')
    assert not defenses.affixAllowed('armour_evasion', 'armour') and not defenses.affixAllowed('armour_evasion', 'evasion') # a hybrid base rolls only the hybrid affix
    assert not defenses.affixAllowed('armour_evasion', 'energy_shield')
    assert defenses.affixAllowed('armour_evasion', 'armour_evasion')
    assert not defenses.affixAllowed('armour', 'armour_evasion')
    assert not defenses.affixAllowed('armour_energy_shield', 'armour_evasion')
    assert not defenses.affixAllowed(None, 'armour_evasion') and defenses.affixAllowed(None, 'armour') and defenses.affixAllowed('armour', 'damage')

def test_part_values_only_touch_their_own_defense():
    values = defenses.partValues('armour_evasion', {'armour': 40, 'evasion': 40}, {'armour': 20}, {'evasion': 0.5})
    assert values == {'armour': 60, 'evasion': 60}

# -- generation -- #

@pytest.mark.parametrize('slot', SLOTS)
def test_every_armour_slot_can_roll_every_hybrid(allHybrid, slot):
    random.seed(3)
    seen = set()
    for _ in range(80):
        item = _make(slot)
        assert defenses.isHybrid(item.defenseType)
        seen.add(item.defenseType)
        assert set(item.defenseParts) == set(defenses.parts(item.defenseType))
        assert all(value > 0 for value in item.defenseParts.values())
        assert item.defenseValue == sum(item.defenseParts.values())
        assert set(item.baseDefenseParts) == set(item.defenseParts)
    assert seen == set(defenses.HYBRID_BASES)

def test_hybrid_defenses_are_weaker_than_pure(allHybrid, monkeypatch):
    random.seed(8)
    pure = []
    monkeypatch.setattr('scripts.items.equipmentFactory.HYBRID_BASE_CHANCE', 0)
    for _ in range(60):
        item = _make('chest', 80, ItemRarity.COMMON)
        if item.defenseType == 'armour':
            pure.append(item.baseDefenseValue)
    monkeypatch.setattr('scripts.items.equipmentFactory.HYBRID_BASE_CHANCE', 1.0)
    for _ in range(60):
        item = _make('chest', 80, ItemRarity.COMMON)
        if item.defenseType == 'armour_evasion':
            assert item.baseDefenseParts['armour'] < max(pure) * 0.7
            assert item.baseDefenseParts['evasion'] < max(pure) * 0.7

def test_hybrid_affixes_only_roll_on_matching_bases(allHybrid):
    random.seed(21)
    hybridAffixStats = set(defenses.HYBRID_BASES)
    sawHybridAffix = False
    for _ in range(300):
        item = _make(random.choice(SLOTS), 85, ItemRarity.LEGENDARY)
        for affix in item.prefixes + item.suffixes:
            if affix.stat in hybridAffixStats:
                sawHybridAffix = True
                assert defenses.affixAllowed(item.defenseType, affix.stat), (item.defenseType, affix.stat)
            else:
                assert defenses.affixAllowed(item.defenseType, affix.stat), (item.defenseType, affix.stat)
    assert sawHybridAffix

def test_pure_items_never_get_hybrid_affixes(monkeypatch):
    monkeypatch.setattr('scripts.items.equipmentFactory.HYBRID_BASE_CHANCE', 0)
    random.seed(4)
    for _ in range(200):
        item = _make(random.choice(SLOTS), 85, ItemRarity.LEGENDARY)
        assert not any(a.stat in defenses.HYBRID_BASES for a in item.prefixes + item.suffixes)

def test_hybrid_affix_is_about_half_of_solo_values():
    solo = getTieredAffix('chest', 'prefixes', affixId='added_armour_t3')
    hybrid = getTieredAffix('chest', 'prefixes', affixId='added_armour_evasion_t3')
    evasion = getTieredAffix('chest', 'prefixes', affixId='added_evasion_t3')
    assert hybrid is not None
    mean = (solo.maxVal + evasion.maxVal) / 2
    assert 0.5 * mean <= hybrid.maxVal <= 0.6 * mean

# -- recalculation -- #

def _hybridItem(defenseType='armour_evasion', slot='chest'):
    random.seed(2)
    item = Equipment(slot, ItemRarity.COMMON, {'defenseType': defenseType, 'baseDefenseParts': {p: 100 for p in defenses.parts(defenseType)},
                                                'defenseParts': {p: 100 for p in defenses.parts(defenseType)}}, {}, {}, [], [], 1, 1, 50)
    item.update()
    return item

def test_hybrid_affix_scales_both_parts():
    item = _hybridItem()
    affix = getTieredAffix('chest', 'prefixes', affixId='increased_armour_evasion_t1')
    affix.rollValue(); affix.baseValue = 50
    item.prefixSlots[0].affix = affix
    item.update()
    assert item.defenseParts == {'armour': 150, 'evasion': 150} and item.defenseValue == 300

def test_flat_pure_affix_only_lifts_its_own_part():
    item = _hybridItem()
    affix = getTieredAffix('chest', 'prefixes', affixId='added_armour_t1')
    affix.rollValue(); affix.baseValue = 25
    item.prefixSlots[0].affix = affix
    item.update()
    assert item.defenseParts == {'armour': 125, 'evasion': 100}

def test_mastery_applies_to_every_part():
    item = _hybridItem('armour_energy_shield')
    item.mastery = 20
    item.update()
    assert item.defenseParts == {'armour': 120, 'energy_shield': 120}

def test_wearer_gets_every_part():
    player = Warrior('Hy')
    base = player._stats['armour'], player._stats['evasion']
    item = _hybridItem('armour_evasion')
    player._equipment['chest'] = item
    player._recalculateStats(False)
    assert player._stats['armour'] == base[0] + 100 and player._stats['evasion'] == base[1] + 100

def test_wearer_gets_energy_shield_from_a_hybrid():
    player = Warrior('Hy')
    before = player._stats['max_energy_shield']
    player._equipment['chest'] = _hybridItem('evasion_energy_shield')
    player._recalculateStats(False)
    assert player._stats['max_energy_shield'] == before + 100

# -- bookkeeping -- #

def test_serialise_round_trip(allHybrid):
    random.seed(6)
    item = _make('feet')
    clone = Equipment.deserialise(item.serialise())
    assert clone.defenseType == item.defenseType
    assert clone.defenseParts == item.defenseParts and clone.baseDefenseParts == item.baseDefenseParts
    assert clone.defenseValue == item.defenseValue

def test_excluded_affixes_for_a_hybrid_base():
    item = _hybridItem('armour_evasion')
    pre, _ = item.getExcludedIds()
    assert {'added_armour', 'increased_evasion', 'added_energy_shield', 'increased_armour_energy_shield'} <= pre and 'added_armour_evasion' not in pre

def test_the_item_shows_both_defenses(allHybrid):
    random.seed(5)
    item = _make('legs')
    shown = str(item)
    for part in defenses.parts(item.defenseType):
        assert part.replace('energy_shield', 'Energy Shield').title() in shown


def test_base_type_rune_moves_between_pure_and_hybrid_bases_and_converts_affixes():
    import random
    from scripts.items.equipmentFactory import EquipmentFactory
    from scripts.items.items import ItemRarity
    from scripts.items.defenses import isHybrid, affixAllowed, parts, PURE_DEFENSES, HYBRID_BASES
    random.seed(21)
    crossed = set()
    for _ in range(150):
        item = EquipmentFactory.create(60, random.choice(['chest', 'head', 'legs', 'feet']), ItemRarity.LEGENDARY)
        for _ in range(4):
            before = isHybrid(item.defenseType)
            assert EquipmentFactory.rerollBaseType(item)
            item.update()
            crossed.add((before, isHybrid(item.defenseType)))
            affixes = [slot.affix for slot in item.prefixSlots if slot.affix]
            assert all(affixAllowed(item.defenseType, a.stat) for a in affixes if a.stat in (*PURE_DEFENSES, *HYBRID_BASES))
            ids = [a.id.rsplit('_t', 1)[0] for a in affixes]
            assert len(ids) == len(set(ids)) # no affix twice, even at different tiers
            if isHybrid(item.defenseType):
                assert set(item.baseDefenseParts) == set(parts(item.defenseType)) == set(item.defenseParts)
            else:
                assert not item.baseDefenseParts
            assert item.defenseValue > 0
    assert crossed == {(False, False), (False, True), (True, False), (True, True)}
