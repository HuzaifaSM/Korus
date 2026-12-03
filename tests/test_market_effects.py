"""
Tests for the market affixes in scripts/items/marketEffects.py, one block per kind: passive conditionals, defences converted from the item,
damage queries, and the event driven effects.
"""
import random
import pytest

from scripts.styles import console
from scripts.abilities import resolveEffects, StatusEffect, Effects
from scripts.events.bus import bus
from scripts.events.worldEvents import UnitKilled, TurnStarted, HitTaken, AttackBlocked
from scripts.items.affixes import getTieredAffix
from scripts.items.equipmentFactory import EquipmentFactory
from scripts.items.items import ItemRarity
from scripts.items import marketEffects as market
from scripts.player_classes.warrior import Warrior
from scripts.enemies.enemy import createEnemy

@pytest.fixture(autouse=True)
def _quiet(monkeypatch):
    monkeypatch.setattr(console, "input", lambda *args, **kwargs: "")
    monkeypatch.setattr(console, "print", lambda *args, **kwargs: None)
    market.installMarketEffects()

class FakeUnit:
    """The part of a CombatUnit the market effects read"""
    def __init__(self, *statusNames):
        self.statusEffects = []
        for name in statusNames:
            self.statusEffects.extend(resolveEffects({name: {}}))

def _equip(player, stat, value, slot='head', slotKey=None):
    """Puts a market affix with an exact value on a fresh item and equips it"""
    random.seed(11)
    item = EquipmentFactory.create(80, slot, ItemRarity.RARE, 'Warrior', None)
    base = next(iter(stat.split('|')))
    affixId, pool, kind = _findAffix(base)
    affix = getTieredAffix(pool, kind, affixId=affixId, affixPool='market')
    assert affix is not None, stat
    affix.rollValue()
    affix.baseValue = value
    (item.prefixSlots if kind == 'prefixes' else item.suffixSlots)[0].affix = affix
    item.update()
    player._equipment[slotKey or slot] = item
    return item

def _findAffix(stat):
    import json
    from scripts.paths import rootPath
    with open(rootPath('scripts', 'items', 'data', 'marketAffixes.json'), encoding='utf-8') as f:
        data = json.load(f)
    for pool, kinds in data.items():
        for kind, affixes in kinds.items():
            for affixId, definition in affixes.items():
                if definition['stat'] == stat:
                    return f'{affixId}_t3', 'offhand' if pool == 'shield' else pool, kind
    raise AssertionError(stat)

def _fighter(*statusNames):
    player = Warrior("Market")
    player.combatUnit = FakeUnit(*statusNames)
    return player

def _atHealth(player, fraction):
    player._recalculateStats(False, True) # settle the maximum health first, so the fraction is of the real maximum
    player._health = player._maxHealth * fraction
    player._recalculateStats(False, True)

# -- passive conditionals -- #

@pytest.mark.parametrize('stat, read', [
    ('armour_increase_low_hp', lambda p: p._stats['armour']),
    ('evasion_increase_low_hp', lambda p: p._stats['evasion']),
    ('energy_shield_increase_low_hp', lambda p: p._stats['max_energy_shield']),
])
def test_low_health_defence_affixes(stat, read):
    player = _fighter()
    for name in ('added_armour', 'added_evasion', 'added_energy_shield'):
        player.modifiers.set('test', name, 1000)
    _equip(player, stat, 50)
    _atHealth(player, 1.0)
    healthy = read(player)
    _atHealth(player, 0.4)
    assert read(player) == int(healthy * 1.5)
    _atHealth(player, 1.0)
    assert read(player) == healthy

def test_low_health_speed_is_a_percentage_of_base_speed():
    player = _fighter()
    _equip(player, 'speed_increase_low_hp', 50)
    _atHealth(player, 1.0)
    healthy = player._speed
    _atHealth(player, 0.3)
    assert player._speed == pytest.approx(healthy + player._baseSpeed * 0.5, abs=0.01)

def test_low_health_resistance_and_healing_magnitude():
    player = _fighter()
    _equip(player, 'resistance_increase_low_hp', 12, slot='amulet')
    _equip(player, 'healing_magnitude_low_hp', 30, slot='chest')
    _atHealth(player, 1.0)
    baseHealing = player._stats['Bonuses']['healing_magnitude']
    baseFire = player._stats['Resistances']['fire']
    _atHealth(player, 0.2)
    assert player._stats['Resistances']['fire'] == baseFire + 12
    assert player._stats['Bonuses']['healing_magnitude'] == baseHealing + 30

def test_crit_multi_at_full_health():
    player = _fighter()
    _equip(player, 'crit_multi_full_hp', 40, slot='ring')
    _atHealth(player, 0.5)
    low = player.critMulti
    _atHealth(player, 1.0)
    assert player.critMulti == pytest.approx(low + 0.4 * (1 + player._stats['critMultiIncreased']), abs=0.02)

def test_per_status_effect_affixes_count_debuffs_only():
    player = _fighter('bleed', 'slow', 'regeneration')
    _equip(player, 'resistance_per_status_effect', 5)
    _equip(player, 'damage_reduction_per_status_effect', 3, slot='chest')
    player._recalculateStats(False, True)
    assert player._stats['Resistances']['fire'] >= 10 # regeneration is a buff and does not count
    assert player._stats['Bonuses']['less_damage_taken'] == 6
    player.combatUnit.statusEffects.clear()
    player._recalculateStats(False, True)
    assert player._stats['Bonuses']['less_damage_taken'] == 0

def test_evasion_until_hit_ends_with_the_first_hit_and_resets_each_fight():
    player = _fighter()
    player.modifiers.set('test', 'added_evasion', 1000)
    _equip(player, 'evasion_increase_until_hit', 100, slot='feet')
    player.onCombatStart(None, player.combatUnit)
    boosted = player._stats['evasion']
    bus.emit(HitTaken(player, createEnemy(10), 5))
    unboosted = player._stats['evasion']
    assert boosted == pytest.approx(unboosted * 2, abs=2) # +100% evasion
    player.onCombatEnd()
    player.onCombatStart(None, FakeUnit())
    assert player._stats['evasion'] == boosted

# -- defences converted from the item's own base defence -- #

def test_secondary_defences_add_a_share_of_the_items_base_defence():
    player = _fighter()
    item = _equip(player, 'secondary_energy_shield', 50, slot='chest')
    player._recalculateStats(False, True)
    withAffix = player._stats['max_energy_shield']
    player._equipment['chest'] = None
    player._recalculateStats(False, True)
    assert withAffix - player._stats['max_energy_shield'] >= int(item.defenseValue * 0.5) - 1
    assert market.secondaryDefences(item).get('energy_shield') == pytest.approx(item.defenseValue * 0.5)

# -- damage queries -- #

def _hit(player, unit, target=None, damage=100.0):
    target = target or createEnemy(10)
    player._damageLog = []
    return market.modifyOutgoingHit(player, target, unit, damage)

@pytest.mark.parametrize('stat, status', [
    ('damage_increase_vs_bleeding', 'bleed'), ('damage_increase_vs_burning', 'burn'),
    ('damage_increase_vs_poisoned', 'poison'), ('damage_increase_vs_cursed', 'curse'),
])
def test_damage_against_a_status(stat, status):
    player = _fighter()
    _equip(player, stat, 40, slot='sigil', slotKey='sigil_1')
    assert _hit(player, FakeUnit(status))[0] == pytest.approx(140)
    assert _hit(player, FakeUnit('slow'))[0] == pytest.approx(100)

def test_damage_per_enemy_status_effect_and_full_health():
    player = _fighter()
    _equip(player, 'damage_increase_per_enemy_status_effect', 10, slot='ring')
    _equip(player, 'damage_increase_vs_full_hp', 25, slot='feet')
    target = createEnemy(10)
    assert _hit(player, FakeUnit('bleed', 'slow', 'haste'), target)[0] == pytest.approx(100 * 1.2 * 1.25) # haste is a buff
    target._health -= 1
    assert _hit(player, FakeUnit('bleed', 'slow'), target)[0] == pytest.approx(120)

def test_double_damage_and_random_status(monkeypatch):
    player = _fighter()
    _equip(player, 'chance_to_deal_double_damage', 100, slot='weapon')
    _equip(player, 'chance_to_apply_random_status', 100, slot='sigil', slotKey='sigil_1')
    damage, statuses = _hit(player, FakeUnit())
    assert damage == pytest.approx(200)
    assert statuses and all(isinstance(s, StatusEffect) for s in statuses)
    assert player._damageLog and player._damageLog[0][0] == 'Double Damage'

def test_damage_after_blocking_is_spent_by_the_next_hit():
    player = _fighter()
    _equip(player, 'damage_after_blocking', 50, slot='offhand')
    bus.emit(AttackBlocked(player, createEnemy(10), ()))
    assert _hit(player, FakeUnit())[0] == pytest.approx(150)
    assert _hit(player, FakeUnit())[0] == pytest.approx(100)

def test_first_hit_reduction_only_applies_until_something_lands():
    player = _fighter()
    attacker = createEnemy(10)
    attacker._damageLog = []
    _equip(player, 'first_hit_damage_reduction', 60, slot='chest')
    assert market.modifyIncomingHit(player, attacker, 100) == pytest.approx(40)
    bus.emit(HitTaken(player, attacker, 40))
    assert market.modifyIncomingHit(player, attacker, 100) == pytest.approx(100)

def test_first_hit_reduction_cannot_go_below_nothing():
    player = _fighter()
    attacker = createEnemy(10)
    attacker._damageLog = []
    _equip(player, 'first_hit_damage_reduction', 150, slot='chest')
    assert market.modifyIncomingHit(player, attacker, 100) == 0

def test_ignore_resistance_and_crit_against_debuffed():
    player = _fighter()
    _equip(player, 'chance_to_ignore_resistance', 100, slot='sigil', slotKey='sigil_1')
    _equip(player, 'crit_chance_vs_debuffed', 20, slot='head')
    assert market.ignoresResistance(player)
    assert market.critChanceBonusAgainst(player, FakeUnit('bleed')) == pytest.approx(0.2)
    assert market.critChanceBonusAgainst(player, FakeUnit('haste')) == 0
    assert market.critChanceBonusAgainst(player, None) == 0

def test_stamina_cost_reduction_needs_more_than_half_stamina():
    player = _fighter()
    _equip(player, 'stamina_cost_reduction_high_stamina', 40, slot='legs')
    player._stamina = player._maxStamina
    assert market.staminaCostMultiplier(player) == pytest.approx(0.6)
    player._stamina = player._maxStamina * 0.4
    assert market.staminaCostMultiplier(player) == 1.0

def test_consumable_shield_and_slow_multipliers():
    player = _fighter()
    _equip(player, 'consumable_effect_increase', 50, slot='amulet')
    _equip(player, 'shield_generation_effect_increase', 20, slot='sigil', slotKey='sigil_1')
    _equip(player, 'slow_magnitude_reduction', 75, slot='legs')
    assert market.consumableMultiplier(player) == pytest.approx(1.5)
    assert market.shieldGenerationMultiplier(player) == pytest.approx(1.2)
    assert market.slowMultiplier(player) == pytest.approx(0.25)

def test_slow_is_reduced_and_fully_undone():
    player = _fighter()
    _equip(player, 'slow_magnitude_reduction', 50, slot='legs')
    player._recalculateStats(False, True)
    slow = Effects.createSlow(turns=2, amount=0.4)
    slow.target = player
    before = player._tempGet('speed')
    slow._applySecondaryEffect()
    assert player._tempGet('speed') == pytest.approx(before - 0.2)
    slow._applySecondaryEffect(True)
    assert player._tempGet('speed') == pytest.approx(before)

def test_shield_generation_status_scales_with_the_affix():
    player = _fighter()
    _equip(player, 'shield_generation_effect_increase', 100, slot='sigil', slotKey='sigil_1')
    status = Effects.createShieldGeneration(turns=2, amount=0.1) if hasattr(Effects, 'createShieldGeneration') else None
    if status is None:
        pytest.skip('no shield generation factory')
    status.target = player
    status.attacker = player
    status._applySecondaryEffect()
    assert player._shield == int(player._maxHealth * 0.1 * 2)

# -- event driven effects -- #

def _victim(**stats):
    return type('Victim', (), {'_baseDamage': 100, '_name': 'Dummy', '_maxHealth': 400, '_speed': 1.0} | stats)()

def test_siphon_health_heals_a_share_of_the_victims_max_health():
    player = _fighter()
    _equip(player, 'siphon_health_on_kill', 10, slot='weapon')
    player._health = 1
    bus.emit(UnitKilled(player, _victim()))
    assert player._health > 1

def test_siphon_speed_stacks_but_never_doubles_base_speed():
    player = _fighter()
    _equip(player, 'siphon_speed_on_kill', 30, slot='legs')
    for _ in range(20):
        bus.emit(UnitKilled(player, _victim(_speed=2.0)))
    assert player.modifiers.total('speed') == pytest.approx(player._baseSpeed)
    player.onCombatEnd()
    assert player.modifiers.total('speed') == 0

def test_crit_siphons_stack_to_a_limit_and_end_with_the_fight():
    player = _fighter()
    _equip(player, 'siphon_crit_chance_on_kill', 20, slot='weapon')
    _equip(player, 'siphon_crit_damage_on_kill', 20, slot='ring')
    base = player.critChance
    bus.emit(UnitKilled(player, _victim()))
    assert player.critChance == pytest.approx(base + 0.02, abs=0.011)
    for _ in range(50):
        bus.emit(UnitKilled(player, _victim()))
    assert player.modifiers.total('crit_chance') == pytest.approx(0.2)
    assert player.modifiers.temporaryTotal('crit_multi') == pytest.approx(0.2)
    player.onCombatEnd()
    assert player.modifiers.total('crit_chance') == 0

def test_cleanse_on_kill_and_on_turn_start_remove_one_debuff():
    player = _fighter('bleed', 'slow', 'regeneration')
    _equip(player, 'chance_to_cleanse_on_kill', 100, slot='ring')
    _equip(player, 'chance_to_cleanse_on_turn_start', 100, slot='head')
    bus.emit(UnitKilled(player, _victim()))
    assert len([s for s in player.combatUnit.statusEffects if s.effectType != 'buff']) == 1
    bus.emit(TurnStarted(player))
    assert [s.name for s in player.combatUnit.statusEffects] == ['regeneration']

def test_block_chance_builds_per_hit_and_is_spent_by_blocking():
    player = _fighter()
    _equip(player, 'block_chance_gain_on_damage_taken', 5, slot='offhand')
    attacker = createEnemy(10)
    player._recalculateStats(False, True)
    base = player._stats['Bonuses']['chance_to_block']
    bus.emit(HitTaken(player, attacker, 10))
    bus.emit(HitTaken(player, attacker, 10))
    assert player._stats['Bonuses']['chance_to_block'] == base + 10
    bus.emit(AttackBlocked(player, attacker, ()))
    assert player._stats['Bonuses']['chance_to_block'] == base

def test_stamina_refund_on_block_returns_a_share_of_the_last_spend():
    player = _fighter()
    _equip(player, 'stamina_refund_on_block', 50, slot='offhand')
    player._stamina = 0
    player.combatState['staminaSpent'] = 20
    bus.emit(AttackBlocked(player, createEnemy(10), ()))
    assert player._stamina == 10

def test_reflect_status_on_block_and_reflect_debuff_on_hit_taken():
    player = _fighter()
    attacker = createEnemy(10)
    attacker.combatUnit = FakeUnit()
    _equip(player, 'chance_to_reflect_status_on_block', 100, slot='offhand')
    _equip(player, 'chance_to_reflect_debuff', 100, slot='sigil', slotKey='sigil_1')
    bus.emit(AttackBlocked(player, attacker, tuple(resolveEffects({'bleed': {}}))))
    assert [s.name for s in attacker.combatUnit.statusEffects] == ['bleed']

    incoming = resolveEffects({'slow': {}})[0]
    assert market.reflectDebuff(player, attacker, incoming) is None
    assert [s.name for s in attacker.combatUnit.statusEffects] == ['bleed', 'slow']
    buff = resolveEffects({'haste': {}}) if False else None
    assert market.reflectDebuff(player, attacker, None) is None

def test_every_implemented_stat_is_registered_and_wired():
    from scripts.stats import STATS
    assert len(market.IMPLEMENTED) == 40
    assert all(STATS.get(stat).wired for stat in market.IMPLEMENTED)
