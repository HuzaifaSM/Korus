"""
The tables each class keeps its own state in: INIT_VALUES (set when the player is made), COMBAT_VALUES (also set when combat ends)
and ASCENDANCY_COMBAT_VALUES (what an ascendancy does differently at the end of combat).
"""
import pytest

from scripts.styles import console
from scripts.player_classes.base import Player, KEEP
from scripts.player_classes.classes import CLASSES, ASCENDANCIES

@pytest.fixture(autouse=True)
def _quiet(monkeypatch):
    monkeypatch.setattr(console, "input", lambda *args, **kwargs: "")
    monkeypatch.setattr(console, "print", lambda *args, **kwargs: None)

CLASS_LIST = [(name, cls) for name, cls in sorted(CLASSES.items())]
CLASS_IDS = [name for name, _ in CLASS_LIST]

def _expected(player, value):
    return value(player) if callable(value) else value

@pytest.mark.parametrize("name,cls", CLASS_LIST, ids=CLASS_IDS)
def test_every_table_entry_is_a_real_attribute_of_a_new_player(name, cls):
    player = cls("State")
    for table in (cls.INIT_VALUES, cls.COMBAT_VALUES):
        for attribute in table:
            assert hasattr(player, attribute), f"{name}.{attribute} is in a table but a new player has no such attribute"

@pytest.mark.parametrize("name,cls", CLASS_LIST, ids=CLASS_IDS)
def test_nothing_is_in_both_tables(name, cls):
    assert not set(cls.INIT_VALUES) & set(cls.COMBAT_VALUES)

@pytest.mark.parametrize("name,cls", CLASS_LIST, ids=CLASS_IDS)
def test_combat_values_come_back_when_combat_is_reset(name, cls):
    player = cls("State")
    sentinel = object()
    for attribute in cls.COMBAT_VALUES:
        current = getattr(player, attribute)
        # a number stays a number: Skin is a property that works with numbers
        setattr(player, attribute, 1 if isinstance(current, int) and not isinstance(current, bool) else sentinel)
    player._resetCombat()
    for attribute, value in cls.COMBAT_VALUES.items():
        assert getattr(player, attribute) == _expected(player, value), f"{name}.{attribute} was not reset by onCombatEnd"

@pytest.mark.parametrize("name,cls", CLASS_LIST, ids=CLASS_IDS)
def test_init_values_are_left_alone_when_combat_is_reset(name, cls):
    player = cls("State")
    changed = {}
    for attribute in cls.INIT_VALUES:
        current = getattr(player, attribute)
        # a number stays a number: some combat values are worked out from init values (a Husk's health sections)
        changed[attribute] = current + 3 if isinstance(current, (int, float)) and not isinstance(current, bool) else object()
        setattr(player, attribute, changed[attribute])
    player._resetCombat()
    assert all(getattr(player, attribute) is changed[attribute] for attribute in cls.INIT_VALUES)

@pytest.mark.parametrize("name,cls", CLASS_LIST, ids=CLASS_IDS)
def test_ending_combat_resets_it(name, cls, monkeypatch):
    player = cls("State")
    resets = []
    monkeypatch.setattr(player, '_resetCombat', lambda: resets.append(1))
    player.onCombatEnd()
    assert resets == [1], f"{name}.onCombatEnd must reach Player.onCombatEnd exactly once"

@pytest.mark.parametrize("name,cls", CLASS_LIST, ids=CLASS_IDS)
def test_a_real_fight_leaves_a_class_as_a_new_player_has_it(name, cls):
    """state that belongs to a combat must not follow the player out of it"""
    import random
    from scripts.combat import CombatManager
    from scripts.enemies.enemy import createEnemy
    from _playthroughLib import _pickAbility, _makeImmortal
    random.seed(11)
    player = cls("State")
    _makeImmortal(player)
    enemies = [createEnemy(5) for _ in range(2)]
    manager = CombatManager()
    manager.startBattle(player, enemies)
    for _ in range(12):
        if manager.checkBattleEnd():
            break
        unit = manager.getCurrentUnit()
        if unit.team == 'player':
            player.onTurnStart(manager)
            alive = [e for e in enemies if not e._isDead]
            if alive:
                manager.performAttack(player, alive[0], _pickAbility(player))
        else:
            manager.enemyTurn(unit.entity, [player])
        manager.nextTurn()
    player.onCombatEnd()
    for attribute, value in cls.COMBAT_VALUES.items():
        assert getattr(player, attribute) == _expected(player, value), f"{name}.{attribute} followed the player out of combat"

@pytest.mark.parametrize("name,cls", CLASS_LIST, ids=CLASS_IDS)
def test_two_players_never_share_a_mutable_default(name, cls):
    first, second = cls("One"), cls("Two")
    for attribute, value in {**cls.INIT_VALUES, **cls.COMBAT_VALUES}.items():
        if isinstance(value, (dict, list, set)):
            assert getattr(first, attribute) is not getattr(second, attribute) and getattr(first, attribute) is not value, f"{name}.{attribute} is shared"

@pytest.mark.parametrize("name,cls", [(n, c) for n, c in CLASS_LIST if c.ASCENDANCY_COMBAT_VALUES], ids=[n for n, c in CLASS_LIST if c.ASCENDANCY_COMBAT_VALUES])
def test_ascendancy_combat_values_are_for_real_ascendancies_and_attributes(name, cls):
    for ascendancy, overrides in cls.ASCENDANCY_COMBAT_VALUES.items():
        assert ascendancy in ASCENDANCIES[name]
        assert all(attribute in cls.COMBAT_VALUES for attribute in overrides), f"{name}/{ascendancy} overrides something that isn't a combat value"

def test_an_ascendancy_can_override_or_keep_a_value_when_combat_ends():
    class Probe(Player):
        COMBAT_VALUES = {'stacks': 3, 'locked': False, 'list': []}
        ASCENDANCY_COMBAT_VALUES = {'Odd': {'stacks': 7, 'locked': KEEP}}
    plain = Probe("Plain", className="Probe")
    odd = Probe("Odd", className="Probe")
    odd._ascendancy = 'Odd'
    for player in (plain, odd):
        player.stacks, player.locked = 99, True
        player.list.append('x')
        player._resetCombat()
    assert (plain.stacks, plain.locked, plain.list) == (3, False, [])
    assert (odd.stacks, odd.locked, odd.list) == (7, True, [])
    assert Probe.COMBAT_VALUES['list'] == [] # the table itself is never the thing that was changed

def test_a_default_can_depend_on_the_player():
    class Probe(Player):
        COMBAT_VALUES = {'threshold': lambda self: self._maxHealth * 2}
    player = Probe("Calc", 30, className="Probe")
    assert player.threshold == player._maxHealth * 2
    player._maxHealth = 100
    player._resetCombat()
    assert player.threshold == 200
