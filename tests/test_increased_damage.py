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
    gained = applyIncreasedDamage(hit, player)
    assert hit.parts['physical'] == 100 and hit.parts['fire'] == 60 and gained == 20


def test_gear_style_bonus_and_modifier_add_together():
    player = _player()
    player._stats['Bonuses']['increased_physical_damage'] = 10
    player.modifiers.set('t', 'increased_physical_damage', 30, lifetime=Lifetime.TURN)
    hit = Hit.single(100, 'physical')
    applyIncreasedDamage(hit, player)
    assert hit.total == 140


def test_no_bonus_leaves_the_hit_alone():
    hit = Hit.single(80, 'cold')
    assert applyIncreasedDamage(hit, _player()) == 0 and hit.total == 80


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
