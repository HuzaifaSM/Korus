"""
Tests for scripts/modifiers.py and the market affixes built on it (scripts/items/marketEffects.py).
"""
import json
import random
import pytest

from scripts.styles import console
from scripts.modifiers import Modifier, ModifierStack, Lifetime
from scripts.events.bus import bus
from scripts.events.worldEvents import UnitKilled
from scripts.items.affixes import getTieredAffix
from scripts.items.equipmentFactory import EquipmentFactory
from scripts.items.items import ItemRarity
from scripts.items.marketEffects import installMarketEffects, IMPLEMENTED
from scripts.player import deserialisePlayer
from scripts.player_classes.warrior import Warrior

@pytest.fixture(autouse=True)
def _quiet(monkeypatch):
    monkeypatch.setattr(console, "input", lambda *args, **kwargs: "")
    monkeypatch.setattr(console, "print", lambda *args, **kwargs: None)

def _itemWithAffix(slot, kind, affixId):
    random.seed(4)
    item = EquipmentFactory.create(80, slot, ItemRarity.RARE, 'Warrior', None)
    affix = getTieredAffix(item.slot if slot != 'sigil' else 'sigil_defensive', kind, affixId=affixId, affixPool='market')
    assert affix is not None, affixId
    affix.rollValue()
    slots = item.prefixSlots if kind == 'prefixes' else item.suffixSlots
    slots[0].affix = affix
    item.update()
    return item, affix

def test_set_replaces_add_stacks_and_zero_removes():
    stack = ModifierStack()
    stack.set('food', 'added_damage', 5)
    stack.set('food', 'added_damage', 8)
    assert stack.total('added_damage') == 8
    stack.add('siphon', 'added_damage', 2)
    stack.add('siphon', 'added_damage', 3)
    assert stack.total('added_damage') == 13
    assert stack.bySource('added_damage') == {'food': 8, 'siphon': 5}
    stack.set('food', 'added_damage', 0)
    assert stack.total('added_damage') == 5

def test_remove_by_source():
    stack = ModifierStack()
    stack.set('shrine', 'added_damage', 4)
    stack.set('shrine', 'thorns', 2)
    stack.set('food', 'thorns', 1)
    stack.remove('shrine', 'thorns')
    assert stack.total('thorns') == 1 and stack.total('added_damage') == 4
    stack.remove('shrine')
    assert stack.total('added_damage') == 0

def test_shorthand_resistances_count_towards_the_real_ones():
    stack = ModifierStack()
    stack.set('shrine', 'elemental_resistance', 10)
    stack.set('amulet', 'fire_resistance', 5)
    assert stack.total('fire_resistance') == 15
    assert stack.total('holy_resistance') == 0

def test_typos_raise():
    with pytest.raises(KeyError):
        ModifierStack().set('food', 'added_damge', 5)

def test_only_permanent_modifiers_are_saved_and_combat_ones_drop():
    stack = ModifierStack()
    stack.set('shrine', 'thorns', 3)
    stack.set('siphon', 'added_damage', 9, permanent=False)
    restored = ModifierStack.deserialise(json.loads(json.dumps(stack.serialise())))
    assert restored.total('thorns') == 3 and restored.total('added_damage') == 0
    stack.clearCombat()
    assert stack.total('added_damage') == 0 and stack.total('thorns') == 3

def test_entity_stats_follow_modifiers():
    player = Warrior("Mod")
    base = player._damage
    resistance = player._stats['Resistances']['fire']
    player.modifiers.set('shrine', 'added_damage', 20)
    player.modifiers.set('shrine', 'elemental_resistance', 12)
    player._recalculateStats(False)
    assert player._damage > base
    assert player._stats['Resistances']['fire'] == resistance + 12
    assert player._stats['Resistances']['holy'] == 0

def test_permanent_modifiers_survive_a_save():
    player = Warrior("Mod")
    player.modifiers.set('shrine', 'thorns', 3)
    player.modifiers.set('siphon', 'added_damage', 9, permanent=False)
    loaded = deserialisePlayer(json.loads(json.dumps(player.serialise())))
    assert loaded.modifiers.total('thorns') == 3
    assert loaded.modifiers.total('added_damage') == 0

def test_combat_end_clears_combat_modifiers():
    player = Warrior("Mod")
    player.modifiers.set('siphon', 'added_damage', 9, permanent=False)
    player.modifiers.set('shrine', 'thorns', 3)
    player.onCombatEnd()
    assert player.modifiers.total('added_damage') == 0 and player.modifiers.total('thorns') == 3

def test_low_health_armour_affix_only_applies_below_half():
    item, affix = _itemWithAffix('sigil', 'suffixes', 'armour_increase_below_half_health_t3')
    player = Warrior("Mod")
    player.modifiers.set('test', 'added_armour', 1000)
    player._equipment['sigil_1'] = item
    assert player.hasLiveConditionalModifiers()

    player._health = player._maxHealth
    player._recalculateStats(False, True)
    healthyArmour = player._stats['armour']

    player._health = player._maxHealth * 0.4
    player._recalculateStats(False, True)
    assert healthyArmour == 1000
    assert player._stats['armour'] == int(1000 * (1 + affix.value / 100))

    player._health = player._maxHealth
    player._recalculateStats(False, True)
    assert player._stats['armour'] == healthyArmour

def test_siphon_damage_stacks_per_kill_and_ends_with_the_fight():
    installMarketEffects()
    item, affix = _itemWithAffix('weapon', 'suffixes', 'siphon_damage_on_kill_t2')
    player = Warrior("Mod")
    player._equipment['weapon'] = item
    player._recalculateStats(False, True)
    before = player._damage

    victim = type('Victim', (), {'_baseDamage': 200, '_name': 'Dummy'})()
    bus.emit(UnitKilled(player, victim))
    bus.emit(UnitKilled(player, victim))

    gained = round(200 * affix.value / 100)
    assert player.modifiers.total('added_damage') == gained * 2
    assert player._damage > before

    player.onCombatEnd()
    player._recalculateStats(False)
    assert player._damage == before

def test_market_effects_install_is_idempotent():
    installMarketEffects()
    installMarketEffects()
    player = Warrior("Mod")
    item, affix = _itemWithAffix('weapon', 'suffixes', 'siphon_damage_on_kill_t2')
    player._equipment['weapon'] = item
    bus.emit(UnitKilled(player, type('V', (), {'_baseDamage': 100, '_name': 'V'})()))
    assert player.modifiers.total('added_damage') == round(100 * affix.value / 100)

def test_implemented_market_stats_are_registered_as_wired():
    from scripts.stats import STATS
    assert all(STATS.get(stat).wired for stat in IMPLEMENTED)

# -- turn-scoped modifiers -- #

def test_turn_modifiers_drop_on_clear_turn_and_nothing_else_does():

    stack = ModifierStack()
    stack.set('a', 'added_damage', 5, lifetime=Lifetime.TURN)
    stack.set('b', 'added_damage', 7, lifetime=Lifetime.COMBAT)
    stack.set('c', 'added_damage', 11)
    assert stack.clearTurn() is True
    assert stack.total('added_damage') == 18
    assert stack.clearTurn() is False # nothing left to drop

def test_a_turn_modifier_is_also_gone_when_combat_ends_and_is_never_saved():

    stack = ModifierStack()
    stack.set('a', 'added_damage', 5, lifetime=Lifetime.TURN)
    stack.set('p', 'added_damage', 2)
    assert [m['source'] for m in stack.serialise()] == ['p']
    stack.clearCombat()
    assert stack.total('added_damage') == 2

def test_lifetime_is_reported_and_permanent_flag_still_works():

    stack = ModifierStack()
    stack.set('t', 'speed', 1, lifetime=Lifetime.TURN); stack.set('c', 'speed', 1, permanent=False); stack.set('p', 'speed', 1)
    lifetimes = {m.source: m.lifetime for m in stack}
    assert lifetimes == {'t': Lifetime.TURN, 'c': Lifetime.COMBAT, 'p': Lifetime.PERMANENT}
    assert [m.permanent for m in stack] == [False, False, True]

def test_stacking_keeps_the_latest_lifetime():

    stack = ModifierStack()
    stack.add('x', 'speed', 1, lifetime=Lifetime.TURN)
    stack.add('x', 'speed', 2, lifetime=Lifetime.TURN)
    assert stack.total('speed') == 3 and stack.clearTurn()

def test_a_turn_buff_lasts_until_the_next_turn_starts():
    import random
    from scripts.combat import CombatManager
    from scripts.enemies.enemy import createEnemy

    random.seed(3)
    player = Warrior('Turn')
    enemy = createEnemy(5)
    cm = CombatManager(); cm.startBattle(player, [enemy])
    while cm.getCurrentUnit().entity is not player: # initiative decides who goes first
        cm.nextTurn()
    player.modifiers.set('test', 'added_damage', 40, lifetime=Lifetime.TURN)
    player._recalculateStats(False, True)
    buffed = player._damage
    cm.nextTurn() # the player's turn ends, the buff persists through the enemy's turn
    assert player.modifiers.total('added_damage') == 40
    player.onTurnStart(cm) # ...and only ends when their next turn begins
    assert player.modifiers.total('added_damage') == 0 and player._damage < buffed


def test_increased_modifiers_reach_the_bonuses_block_as_whole_percentages():
    from scripts.player_classes.warrior import Warrior
    player = Warrior('Percent')
    player.modifiers.set('t', 'increased_damage_taken', 20, permanent=False)
    player._recalculateStats(False, True)
    assert player._stats['Bonuses']['increased_damage_taken'] == 20 # used to be round(20 / 100) = 0
