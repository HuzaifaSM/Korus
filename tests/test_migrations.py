"""
Tests for scripts/migrations.py: old serialised data has to come out of deserialise() looking like current data,
and everything serialised now has to carry the current schema version.
"""
import json
import random
import pytest

from scripts.styles import console
from scripts.migrations import ENTITY, EQUIPMENT, LEGACY_CATEGORICAL_RESISTANCES, MigrationChain
from scripts.player import deserialisePlayer
from scripts.player_classes.warrior import Warrior
from scripts.items.equipment import Equipment
from scripts.items.equipmentFactory import EquipmentFactory
from scripts.items.items import ItemRarity
from scripts.runeDrops import getRuneObject

@pytest.fixture(autouse=True)
def _quiet(monkeypatch):
    monkeypatch.setattr(console, "input", lambda *args, **kwargs: "")
    monkeypatch.setattr(console, "print", lambda *args, **kwargs: None)

def _modernPlayer():
    random.seed(3)
    player = Warrior("Migrant")
    player.gainExperience(2000)
    player.rageEffect = 1.35
    return player

def test_everything_serialised_is_stamped_with_the_current_version():
    player = _modernPlayer()
    item = EquipmentFactory.create(30, 'weapon', ItemRarity.RARE, 'Warrior', None)
    assert player.serialise()['schemaVersion'] == ENTITY.current
    assert item.serialise()['schemaVersion'] == EQUIPMENT.current

def test_legacy_player_data_is_upgraded_on_load():
    data = json.loads(json.dumps(_modernPlayer().serialise())) # a real save is plain json, not the live stat dicts
    del data['schemaVersion']
    data['rageEffeect'] = data.pop('rageEffect') # the misspelt key older saves were written with
    for legacy in LEGACY_CATEGORICAL_RESISTANCES:
        data['stats']['Resistances'][legacy] = 40
        data['stats']['Max_Resistances'][legacy] = 75

    player = deserialisePlayer(data)

    assert player.rageEffect == pytest.approx(1.35)
    for legacy in LEGACY_CATEGORICAL_RESISTANCES:
        assert legacy not in player._stats['Resistances']
        assert legacy not in player._stats['Max_Resistances']
    assert data['schemaVersion'] == ENTITY.current

def test_legacy_soulbound_affix_gets_its_flag_back():
    random.seed(1) # this seed rolls an item with a free slot, which the soulbound rune needs
    item = EquipmentFactory.create(90, 'weapon', ItemRarity.EPIC, 'Warrior', None)
    result = getRuneObject('unique', 'soulbound').apply(item, Warrior("Binder"))
    assert result.success, result.message
    data = json.loads(json.dumps(item.serialise()))
    bound = [s['affix'] for s in data['prefixSlots'] + data['suffixSlots'] if s['affix'] and 'soulbound_soulbound_' in s['affix']['id']]
    assert bound, "the soulbound rune should have added a soulbound affix"

    del data['schemaVersion']
    for affixData in bound:
        affixData.pop('soulbound', None) # saved before the flag existed

    assert Equipment.deserialise(data).soulbound

def test_upgrading_is_idempotent_and_leaves_newer_data_alone():
    data = {'stats': {'Resistances': {'all': 5}, 'Max_Resistances': {}, 'Permanent': {}, 'Temporary': {}}}
    ENTITY.upgrade(data)
    assert data['schemaVersion'] == ENTITY.current
    assert 'all' not in data['stats']['Resistances']

    snapshot = repr(data)
    ENTITY.upgrade(data)
    assert repr(data) == snapshot

    future = {'schemaVersion': ENTITY.current + 5, 'stats': {'Resistances': {'all': 5}}}
    ENTITY.upgrade(future)
    assert future['schemaVersion'] == ENTITY.current + 5 and 'all' in future['stats']['Resistances']

def test_steps_must_be_registered_in_order():
    chain = MigrationChain('probe')
    with pytest.raises(AssertionError):
        chain.step(1)(lambda data: None)
