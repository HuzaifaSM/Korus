"""
Entity.heal stops at _healCeiling() and Entity.damage stops at _healthFloor(), for classes whose health is not one plain bar.
"""
import pytest

from scripts.styles import console
from scripts.player_classes.warrior import Warrior

@pytest.fixture(autouse=True)
def _quiet(monkeypatch):
    monkeypatch.setattr(console, "input", lambda *args, **kwargs: "")
    monkeypatch.setattr(console, "print", lambda *args, **kwargs: None)

def _player(health=20, ceiling=None, floor=None, monkeypatch=None):
    player = Warrior("Bar")
    player._stats['Bonuses']['healing_magnitude'] = 100
    player._maxHealth = 100
    player._health = health
    if ceiling is not None:
        monkeypatch.setattr(player, '_healCeiling', lambda: ceiling)
    if floor is not None:
        monkeypatch.setattr(player, '_healthFloor', lambda: floor)
    return player

def test_without_a_ceiling_a_heal_is_unchanged(monkeypatch):
    player = _player(20)
    assert player.heal(30) == 30 and player._health == 50
    assert player.heal(500) == 500 and player._health == 100 # ordinary overhealing still reports the whole heal

def test_a_heal_stops_at_the_ceiling(monkeypatch):
    player = _player(20, ceiling=25, monkeypatch=monkeypatch)
    assert player.heal(10) == 5 and player._health == 25

def test_a_heal_the_ceiling_cuts_off_entirely_does_nothing(monkeypatch):
    player = _player(25, ceiling=25, monkeypatch=monkeypatch)
    assert player.heal(10) == 0 and player._health == 25

def test_the_clipped_part_is_reported(monkeypatch):
    player = _player(20, ceiling=25, monkeypatch=monkeypatch)
    seen = []
    monkeypatch.setattr(player, 'onHealClipped', lambda lost, reason=None: seen.append((lost, reason)))
    player.heal(12, reason='Test')
    assert seen == [(7, 'Test')]
    seen.clear()
    player.heal(3) # fits in the section again? health is 25 now so all of it is cut
    assert seen == [(3, None)]

def test_a_heal_can_ignore_the_ceiling(monkeypatch):
    player = _player(20, ceiling=25, monkeypatch=monkeypatch)
    assert player.heal(30, ignoreCeiling=True) == 30 and player._health == 50

def test_on_heal_only_hears_about_what_landed(monkeypatch):
    player = _player(20, ceiling=25, monkeypatch=monkeypatch)
    landed = []
    monkeypatch.setattr(player, 'onHeal', lambda amount: landed.append(amount))
    player.heal(10)
    assert landed == [5]
    player.heal(10)
    assert landed == [5] # nothing landed the second time

def test_damage_stops_at_the_floor(monkeypatch):
    player = _player(60, floor=40, monkeypatch=monkeypatch)
    player.damage(50, 'true')
    assert player._health == 40

def test_damage_does_not_pull_health_up_to_the_floor(monkeypatch):
    player = _player(30, floor=40, monkeypatch=monkeypatch)
    player.damage(10, 'true')
    assert player._health == 30 # already below it, so it just cannot go lower

def test_a_floor_of_zero_changes_nothing(monkeypatch):
    player = _player(60)
    player.damage(50, 'true')
    assert player._health == 10
