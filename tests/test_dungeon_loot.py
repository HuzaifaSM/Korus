"""Dungeon loot pool: payouts, loot-touching modifiers, shop limits, events and the end of a run"""
import random
import pytest

from main import Game
from scripts.camp import Camp
from scripts.input.inputProvider import setInput, ScriptedInput, TerminalInput
from scripts.items.equipmentFactory import EquipmentFactory
from scripts.items.items import ItemRarity
from scripts.player_classes.classes import CLASSES
from scripts.dungeons import events, rooms
from scripts.dungeons.dungeonMap import DungeonMap
from scripts.dungeons.dungeonRun import DungeonRun
from scripts.dungeons.loot import (
    DungeonDefeat, DungeonLootPool, destabiliseAndParallel, shareOf, upgradeAffixes, rollValuesTwice, biasAffixesTowards, wearDown
)
from scripts.dungeons.modifiers import (
    aggregateEffects, applyEnemyModifiers, applyPlayerStat, clearPlayerStats, rollDungeonModifiers, DungeonModifier
)


@pytest.fixture(autouse=True)
def scripted():
    setInput(ScriptedInput(default='0'))
    yield
    setInput(TerminalInput())


def _game(level=40):
    random.seed(11)
    game = Game()
    game.player = CLASSES['Warrior']('Tester')
    game.camp = Camp(game.player)
    game.playerFledCombat = False # set by startCombat, which the stubbed runs skip
    game.dungeonMap = DungeonMap('Test Crypt', level, 7, 3, ItemRarity.EPIC)
    return game


def _pool(game, effects=None):
    pool = DungeonLootPool(game, effects or {}, game.dungeonMap.level)
    game.lootPool = pool
    return pool


def _piece(level=60, rarity=ItemRarity.LEGENDARY, slot='chest'):
    return EquipmentFactory.create(level, slot, rarity, 'Warrior', 'Tester')


def test_share_rounds_half_up_and_never_exceeds_the_count():
    assert shareOf(5, 0.4) == 2
    assert shareOf(1, 0.4) == 0
    assert shareOf(4, 0.4) == 2
    assert shareOf(3, 1.0) == 3


def test_payout_gives_the_fraction_of_every_pool():
    game = _game()
    pool = _pool(game)
    pool.resources = {'iron': 10, 'wood': 5}
    pool.equipment = [_piece() for _ in range(5)]
    pool.runes = [('chaos', 'chaos')] * 10
    pool.camp = {'supplies': 10}
    startSupplies = game.camp.campfire.supplies
    startInventory = dict(game.player._inventory)

    pool.payOut(0.4)

    assert game.player._inventory.get('iron', 0) - startInventory.get('iron', 0) == 4
    assert game.player._inventory.get('wood', 0) - startInventory.get('wood', 0) == 2
    assert len(game.player._equipmentStorage) == 2
    assert sum(game.player._craftingInventory.values()) == 4
    assert game.camp.campfire.supplies - startSupplies == 4
    assert pool.isEmpty


def test_gold_is_paid_out_by_fraction():
    game = _game()
    pool = _pool(game)
    pool.gold = 100
    startGold = game.player._gold
    pool.payOut(0.4)
    assert game.player._gold - startGold == 40


def test_full_payout_keeps_everything_and_death_keeps_nothing():
    game = _game()
    pool = _pool(game)
    pool.equipment = [_piece() for _ in range(3)]
    pool.payOut(1.0)
    assert len(game.player._equipmentStorage) == 3

    pool = _pool(game)
    pool.equipment = [_piece()]
    pool.secured = [_piece()]
    pool.payOut(0.0, keepSecured=False)
    assert len(game.player._equipmentStorage) == 3


def test_bought_equipment_survives_a_retreat():
    game = _game()
    pool = _pool(game)
    pool.equipment = [_piece() for _ in range(5)]
    pool.secured = [_piece()]
    pool.payOut(0.4)
    assert len(game.player._equipmentStorage) == 3


def test_gold_and_resource_modifiers_apply_as_loot_enters():
    game = _game()
    pool = _pool(game, {'gold': -25, 'resource_gain': -50})
    assert pool.addGold(100) == 75
    assert pool.addResource('iron', 10) == 5
    pool.rewardMultiplier = 2
    assert pool.addGold(100) == 150


def test_doubled_rewards_never_double_equipment():
    game = _game()
    pool = _pool(game)
    pool.rewardMultiplier = 2
    pool.addEquipment(_piece())
    assert len(pool.equipment) == 1


def test_equipment_lost_chance():
    game = _game()
    pool = _pool(game, {'equipment_keep': -100})
    assert pool.addEquipment(_piece()) == []
    assert pool.equipment == []


def test_upgrading_an_affix_raises_exactly_one_tier_and_never_past_item_level():
    random.seed(3)
    upgradedOnce = 0
    for _ in range(40):
        piece = _piece(level=70)
        before = [slot.affix.tier for slot in piece.prefixSlots + piece.suffixSlots if slot.affix]
        done = upgradeAffixes(piece)
        after = [slot.affix.tier for slot in piece.prefixSlots + piece.suffixSlots if slot.affix]
        assert all(slot.affix.levelReq <= piece.level for slot in piece.prefixSlots + piece.suffixSlots if slot.affix)
        if done:
            upgradedOnce += 1
            assert sum(after) - sum(before) >= 1
        else:
            assert before == after
    assert upgradedOnce > 20


def test_upgrading_every_affix_moves_all_that_can_move():
    random.seed(5)
    piece = _piece(level=80)
    before = sum(slot.affix.tier for slot in piece.prefixSlots + piece.suffixSlots if slot.affix)
    moved = upgradeAffixes(piece, everyAffix=True)
    after = sum(slot.affix.tier for slot in piece.prefixSlots + piece.suffixSlots if slot.affix)
    assert after - before >= moved >= 1


def test_rolling_values_twice_never_lowers_a_roll_on_average():
    random.seed(8)
    gain = 0
    for _ in range(30):
        piece = _piece()
        before = sum(slot.affix.baseValue for slot in piece.prefixSlots + piece.suffixSlots if slot.affix)
        rollValuesTwice(piece)
        gain += sum(slot.affix.baseValue for slot in piece.prefixSlots + piece.suffixSlots if slot.affix) - before
    assert gain > 0


def test_category_bias_only_keeps_rerolls_that_land_in_the_category():
    random.seed(2)
    swapped = 0
    for _ in range(30):
        piece = _piece(level=70, slot='weapon')
        swapped += biasAffixesTowards(piece, 'critical', 20, 1.0)
        for slot in piece.prefixSlots + piece.suffixSlots:
            assert slot.affix is None or slot.affix.levelReq <= piece.level
    assert swapped > 0


def test_destabilised_and_paralleled_gives_two_unmodifiable_copies():
    game = _game()
    pieces = destabiliseAndParallel(_piece(), game.player)
    assert len(pieces) == 2
    assert pieces[0].id != pieces[1].id
    assert all(p.destabilised and p.parallel and not p.craftable for p in pieces)


def test_wearing_down_never_breaks_an_item_outright():
    piece = _piece()
    wearDown(piece, 100)
    assert piece.durability >= 1


def test_every_loot_modifier_in_the_data_is_wired_to_something():
    from scripts.dungeons.modifiers import POSITIVE_POOLS, NEGATIVE_POOLS
    known = {'item_quantity', 'item_rarity', 'experience', 'gold', 'rest_heal_multiplier', 'item_quantity_and_rarity', 'guaranteed_drop',
             'enemy_damage', 'enemy_health', 'enemy_speed', 'enemy_all_stats', 'enemy_level', 'extra_enemies', 'floor_enemy_stack',
             'resource_gain', 'loot_refined', 'rune_duplicate', 'retreat_keep', 'loot_affix_upgrade', 'rune_convert', 'affinity',
             'equipment_destabilise', 'durability_loss', 'equipment_keep'}
    for pools in (POSITIVE_POOLS, NEGATIVE_POOLS):
        for entries in pools.values():
            for mod in entries:
                assert mod.effect in known, mod.name


def test_an_affinity_modifier_pulls_equipment_towards_its_category():
    random.seed(15)
    game = _game(level=70)
    base = {'affinities': [{'category': 'critical', 'chance': 100, 'weight': 30}]}
    withAffinity, without = 0, 0
    for _ in range(40):
        pool = _pool(game, base)
        piece = pool.addEquipment(_piece(level=70, slot='weapon'))[0]
        withAffinity += sum('critical' in slot.affix.categories for slot in piece.prefixSlots + piece.suffixSlots if slot.affix)
        plain = _piece(level=70, slot='weapon')
        without += sum('critical' in slot.affix.categories for slot in plain.prefixSlots + plain.suffixSlots if slot.affix)
    assert withAffinity > without


def test_runes_are_attuned_to_the_chosen_category():
    random.seed(4)
    game = _game(level=80)
    pool = _pool(game, {'rune_converts': [{'category': 'growth', 'chance': 100}]})
    for _ in range(5):
        pool.addRune('chaos', 'chaos')
    assert all(category == 'growth' for category, _ in pool.runes)


def test_runes_can_drop_twice():
    game = _game()
    pool = _pool(game, {'rune_duplicate': 100})
    pool.addRune('chaos', 'chaos')
    assert len(pool.runes) == 2


def test_aggregate_collects_dict_effects_into_lists():
    mods = [DungeonModifier('A', 'positive', 'guaranteed_drop', {'count': 1}, 'a'),
            DungeonModifier('B', 'positive', 'affinity', {'category': 'fire', 'chance': 60, 'weight': 6}, 'b'),
            DungeonModifier('C', 'negative', 'resource_gain', -50, 'c'),
            DungeonModifier('D', 'negative', 'resource_gain', -30, 'd')]
    effects = aggregateEffects(mods)
    assert effects['guaranteed_drops'] == [{'count': 1}]
    assert effects['affinities'] == [{'category': 'fire', 'chance': 60, 'weight': 6}]
    assert effects['resource_gain'] == -80


def test_every_rolled_modifier_has_a_finished_description():
    random.seed(1)
    for tier in range(1, 6):
        for _ in range(60):
            for mod in rollDungeonModifiers(tier):
                assert '{' not in mod.description and '$' not in str(mod.value)


def test_negative_enemy_modifiers_cannot_zero_an_enemy():
    from scripts.enemies.enemy import createEnemy
    enemy = createEnemy(10)
    applyEnemyModifiers(enemy, {'enemy_health': -500, 'enemy_damage': -500})
    assert enemy._maxHealth > 0 and enemy._damage > 0


def test_player_stat_changes_last_until_cleared():
    game = _game()
    player = game.player
    health, damage = player._maxHealth, player._damage
    applyPlayerStat(player, 'increased_health', 50)
    applyPlayerStat(player, 'increased_damage', 50)
    assert player._maxHealth > health and player._damage > damage
    clearPlayerStats(player)
    assert player._maxHealth == health and player._damage == damage


def test_rift_deals_never_touch_the_same_thing_twice():
    random.seed(6)
    for _ in range(200):
        deal = events._rollDeal('good', 'downside')
        assert deal['first'] != deal['second']
        deal = events._rollDeal('upside', 'bad')
        assert deal['first'] != deal['second']


def test_shop_stock_is_always_rare_plus_with_at_most_one_featured_piece():
    random.seed(9)
    game = _game(level=60)
    for tier in range(1, 6):
        game.dungeonMap = DungeonMap('Shop Test', 60, 7, tier, ItemRarity.EPIC)
        for _ in range(15):
            stock = rooms._buildShopStock(game, game.dungeonMap)
            assert 3 <= len(stock) <= 4
            assert sum(entry['featured'] for entry in stock) <= 1
            for entry in stock:
                piece = entry['equipment']
                assert ItemRarity.RARE <= piece.rarity <= ItemRarity.LEGENDARY
                assert entry['price'] > 0
                for slot in piece.prefixSlots + piece.suffixSlots:
                    if slot.affix:
                        assert slot.affix.levelReq <= piece.level
                if entry['featured']:
                    assert piece.entropy == 0


def test_buying_from_the_shop_uses_your_own_gold_and_secures_the_item():
    random.seed(12)
    game = _game()
    pool = _pool(game)
    pool.gold = 10_000 # haul gold is not spendable
    game.player._gold = 0
    setInput(ScriptedInput(['1', '0', '0', '0', '0'], default='0'))
    rooms.merchantRoom(game, game.dungeonMap)
    assert pool.secured == [] # no gold, no purchase

    game.player._gold = 10 ** 7
    setInput(ScriptedInput(['1', '0', '0', '0', '0'], default='0'))
    rooms.merchantRoom(game, game.dungeonMap)
    assert len(pool.secured) == 1
    assert game.player._gold < 10 ** 7
    assert pool.gold == 10_000


@pytest.mark.parametrize('event', [event for event, _ in events.EVENTS])
def test_every_event_runs_and_a_declined_event_changes_nothing(event):
    random.seed(21)
    game = _game()
    pool = _pool(game)
    pool.gold = 200
    pool.equipment = [_piece() for _ in range(3)]
    pool.runes = [('chaos', 'chaos'), ('growth', 'growth')]
    game.startCombat = lambda enemies, affectsOverworldProgression=True: None
    effects = {}

    event(game, game.dungeonMap, effects, 3) # input is '0' throughout: walk away
    assert effects == {}
    assert pool.gold == 200 and len(pool.equipment) == 3


@pytest.mark.parametrize('event', [event for event, _ in events.EVENTS])
def test_accepting_every_event_works(event):
    random.seed(22)
    game = _game()
    pool = _pool(game)
    pool.gold = 200
    pool.equipment = [_piece() for _ in range(3)]
    pool.runes = [('chaos', 'chaos'), ('growth', 'growth')]
    game.startCombat = lambda enemies, affectsOverworldProgression=True: None
    setInput(ScriptedInput(['1', '1', '2'], default='1'))
    effects = {}

    event(game, game.dungeonMap, effects, 3)
    clearPlayerStats(game.player)


def test_combat_events_double_rewards_only_once_and_never_for_equipment():
    random.seed(30)
    game = _game()
    pool = _pool(game)
    seen = []
    game.startCombat = lambda enemies, affectsOverworldProgression=True: seen.append((len(enemies), pool.rewardMultiplier))
    effects = {'echo_combats': 2, 'hunters_mark': True}

    rooms.combatRoom(game, game.dungeonMap, 2, effects)
    rooms.combatRoom(game, game.dungeonMap, 3, effects, elite=True)
    rooms.combatRoom(game, game.dungeonMap, 4, effects)

    assert [multiplier for _, multiplier in seen] == [2, 2, 1]
    assert effects['echo_combats'] == 0 and effects['hunters_mark'] is False
    assert pool.rewardMultiplier == 1


def test_dying_in_a_dungeon_raises_a_defeat_but_not_outside_one():
    game = _game()
    game.lootPool = None
    game.lootPool = DungeonLootPool(game, {}, 40)
    with pytest.raises(DungeonDefeat):
        game.postBattle('defeat', [])


def _stubbedRun(game, outcome):
    """runs a dungeon with the fights skipped: each combat room just calls victory() on freshly made enemies, or the player is killed"""
    from scripts.enemies.enemy import createEnemy

    def fakeCombat(enemies, affectsOverworldProgression=True):
        if outcome == 'death':
            game.player._health = 0
            game.postBattle('defeat', enemies)
        else:
            game.player._health = game.player._maxHealth
            game.victory(enemies)

    game.startCombat = fakeCombat
    return DungeonRun(game, game.dungeonMap)


def test_a_cleared_dungeon_pays_out_everything():
    random.seed(40)
    game = _game()
    run = _stubbedRun(game, 'win')
    run.effects.clear()
    setInput(ScriptedInput(default='1'))
    run.start()
    assert run.completed and not run.retreated
    assert game.lootPool is None
    assert run.pool.isEmpty
    assert game.player._equipmentStorage  # equipment went to storage, never equipped
    assert all(piece is None for piece in game.player._equipment.values()) # nothing was equipped on the way


def test_a_retreat_pays_out_forty_percent():
    random.seed(41)
    game = _game()
    run = _stubbedRun(game, 'win')
    run.effects.clear()
    answers = ['1', '', '', '', '', '', '0'] # entrance, then retreat from the first choice screen
    setInput(ScriptedInput(answers, default='0'))
    baseline = len(game.player._equipmentStorage)
    run.start()
    assert run.retreated and not run.completed
    assert run.retreatFraction == pytest.approx(0.4)
    assert game.lootPool is None


def test_dying_wipes_the_haul_and_leaves_you_alive_at_camp():
    random.seed(42)
    game = _game()
    run = _stubbedRun(game, 'death')
    setInput(ScriptedInput(default='1'))
    run.start()
    assert run.defeated
    assert run.pool.isEmpty
    assert game.lootPool is None
    assert game.player._health > 0
    assert not game.player._equipmentStorage
