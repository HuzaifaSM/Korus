"""Per-type increased damage, and the added_health stat"""
from scripts.hit import Hit
from scripts.items.damageMixing import applyIncreasedDamage
from scripts.player_classes.warrior import Warrior
from scripts.modifiers import Lifetime


def _player():
    return Warrior('Increased')


def test_only_the_matching_type_is_increased():
    player = _player()
    player.modifiers.set('t', 'increased_fire_damage', 50)
    hit = Hit.single(100, 'physical').add('fire', 40)
    applyIncreasedDamage(hit, player)
    gained = hit.applyIncreases() # queued by applyIncreasedDamage, applied once combat has gathered every increase
    assert hit.parts['physical'] == 100 and hit.parts['fire'] == 60 and gained == 20


def test_gear_style_bonus_and_modifier_add_together():
    player = _player()
    player._stats['Bonuses']['increased_physical_damage'] = 10
    player.modifiers.set('t', 'increased_physical_damage', 30, lifetime=Lifetime.TURN)
    hit = Hit.single(100, 'physical')
    applyIncreasedDamage(hit, player)
    hit.applyIncreases()
    assert hit.total == 140


def test_no_bonus_leaves_the_hit_alone():
    hit = Hit.single(80, 'cold')
    applyIncreasedDamage(hit, _player())
    assert hit.applyIncreases() == 0 and hit.total == 80


def test_group_increase_is_added_to_the_types_own_not_multiplied():
    player = _player()
    player.modifiers.set('t', 'increased_fire_damage', 20)
    player.modifiers.set('t', 'increased_elemental_damage', 10)
    hit = Hit.single(100, 'fire').add('physical', 100)
    applyIncreasedDamage(hit, player)
    hit.applyIncreases()
    assert hit.parts['fire'] == 130 and hit.parts['physical'] == 100 # +30%, not 1.2 * 1.1


def test_class_style_increases_share_the_pool_and_more_comes_after():
    hit = Hit.single(100, 'physical')
    hit.increase(0.2, 'a').increase(0.3, 'b').more(0.5, 'c')
    hit.applyIncreases()
    assert hit.total == 75 # (100 * 1.5) * 0.5
    assert [reason for reason, _, _ in hit.applied] == ['a', 'b', 'c']


def test_projected_total_changes_nothing():
    hit = Hit.single(100, 'fire').increase(0.5, 'a')
    assert hit.projectedTotal() == 150 and hit.total == 100 and len(hit.increases) == 1


def test_collapsing_to_one_type_applies_queued_increases_first():
    hit = Hit.single(100, 'chaos').increase(0.5, 'a', ('chaos',))
    hit.retype('true')
    assert hit.parts == {'true': 150}


def test_added_health_raises_max_health_and_ends_with_its_lifetime():
    player = _player()
    player._recalculateStats(False, True)
    base = player._maxHealth
    player.modifiers.set('t', 'added_health', 25, lifetime=Lifetime.TURN)
    player._recalculateStats(False, True)
    assert player._maxHealth == base + 25
    player.modifiers.clearTurn()
    player._recalculateStats(False, True)
    assert player._maxHealth == base


def test_damage_taken_is_its_own_pool_after_the_damage_dealt_pool():
    hit = Hit.single(100, 'fire')
    hit.increase(0.5, 'dealt')
    hit.increaseTaken(0.2, 'a').increaseTaken(-0.1, 'b').moreTaken(0.5, 'less')
    assert hit.projectedTotal() == 100 * 1.5 * 1.1 * 0.5 # dealt and taken stay separate, the taken increases add to each other
    hit.applyIncreases()
    assert hit.total == 150
    hit.applyTaken()
    assert abs(hit.total - 82.5) < 1e-9


def test_typed_taken_effects_only_touch_their_types():
    hit = Hit.single(100, 'fire').add('physical', 100)
    hit.increaseTaken(0.1, 'a', ('fire',)).moreTaken(0.9, 'b', ('physical',))
    hit.applyTaken()
    assert abs(hit.parts['fire'] - 110) < 1e-9 and abs(hit.parts['physical'] - 90) < 1e-9
