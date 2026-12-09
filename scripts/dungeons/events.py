import json
import random
from typing import Callable, Dict, List, Optional

from ..events.bus import bus
from ..events.events import Narration
from ..items.items import ItemRarity
from ..paths import rootPath
from ..runeDrops import getRuneObject, rollGuaranteedRunes
from ..styles import clearScreen, console, pause, printHeader, printInfo, printSuccess, printWarning
from .loot import upgradeAffixes
from .modifiers import applyPlayerStat
from .rooms import combatRoom, rollDungeonEquipment
from scripts.input.inputProvider import ask

def _loadRifts() -> Dict[str, List[Dict]]:
    with open(rootPath('scripts', 'dungeons', 'data', 'rifts.json'), 'r') as f:
        return json.load(f)

RIFT_DEALS = _loadRifts()

def _say(text: str):
    bus.emit(Narration(text))

def _offer(*lines: str) -> str:
    """prints numbered choices and returns what the player typed. Anything but a listed number counts as walking away"""
    for number, line in enumerate(lines, 1):
        _say(f"[dim]{number}.[/dim] {line}")
    _say(f"[dim]0.[/dim] Walk away")
    return ask("\n[cyan]>[/cyan] ").strip()

def _addEffect(effects: Dict, key: str, amount: float):
    effects[key] = effects.get(key, 0) + amount

def _loseHealth(player, fraction: float) -> int:
    cost = max(1, round(player._health * fraction))
    player._health = max(1, player._health - cost)
    return cost

def _dungeonLevelRarityBonus(effects: Dict) -> float:
    return effects.get('item_rarity', 0) / 100

# -- Gambler's Altar -- #
def _eventGamblersAltar(game, dungeonMap, effects, currentFloor):
    _say("[gold1]An altar covered in worn dice. Every roll you make here will be remembered.[/gold1]")
    choice = _offer("Roll for fortune: [green]+25% Item Rarity[/green], but [red]enemies deal 15% more damage[/red] for the rest of the dungeon")
    if choice == '1':
        _addEffect(effects, 'item_rarity', 25)
        _addEffect(effects, 'enemy_damage', 15)
        printSuccess("The dice settle. The dungeon takes notice.")
    else:
        printInfo("You leave the dice where they lie.")

# -- Bloodied Idol -- #
def _eventBloodiedIdol(game, dungeonMap, effects, currentFloor):
    player = game.player
    _say("[red]A stone idol, its open palms stained dark. It wants something you carry.[/red]")
    choice = _offer("Give blood: lose [red]30% of your current health[/red], gain [green]+25% Item Quantity[/green] for the rest of the dungeon")
    if choice == '1':
        if player._health / player._maxHealth < 0.4:
            printWarning("You're too weak to give any more. The idol stays silent.")
            return
        cost = _loseHealth(player, 0.3)
        _addEffect(effects, 'item_quantity', 25)
        printSuccess(f"The idol drinks {cost} health. The dungeon feels more generous.")
    else:
        printInfo("You leave the idol hungry.")

# -- Rift Tear -- #
def _rollDeal(goodKey: str, costKey: str) -> Dict:
    """pairs a pick from one pool with a pick from another, never touching the same thing twice (no +health and -health in one deal)"""
    def touched(entry):
        return set(entry.get('effects', {})) | set(entry.get('playerStats', {}))

    for _ in range(25):
        first, second = random.choice(RIFT_DEALS[goodKey]), random.choice(RIFT_DEALS[costKey])
        if not touched(first) & touched(second):
            break
    effects, stats = {}, {}
    for part in (first, second):
        for key, amount in part.get('effects', {}).items():
            _addEffect(effects, key, amount)
        for key, amount in part.get('playerStats', {}).items():
            _addEffect(stats, key, amount)
    return {'first': first['description'], 'second': second['description'], 'effects': effects, 'playerStats': stats}

def _eventRiftTear(game, dungeonMap, effects, currentFloor):
    _say("[magenta]The air splits. Through it, two versions of this dungeon: neither is kind.[/magenta]")
    safer = _rollDeal('good', 'downside')
    riskier = _rollDeal('upside', 'bad')
    choice = _offer(
        f"[green]{safer['first']}[/green], but [red]{safer['second']}[/red]",
        f"[red]{riskier['second']}[/red], but [green]{riskier['first']}[/green]",
    )
    deal = {'1': safer, '2': riskier}.get(choice)
    if deal is None:
        printInfo("The rift seals itself.")
        return
    for key, amount in deal['effects'].items():
        _addEffect(effects, key, amount)
    for stat, amount in deal['playerStats'].items():
        applyPlayerStat(game.player, stat, amount)
    printSuccess("You step through. The dungeon is different now.")

# -- Mimic Chest -- #
def _eventMimicChest(game, dungeonMap, effects, currentFloor):
    player = game.player
    _say("[yellow]A chest sits in the middle of the room, and it is breathing.[/yellow]")
    choice = _offer("Open it: [red]a fight against an Elite[/red], but [green]a guaranteed Rare+ piece of equipment and bonus gold[/green]")
    if choice != '1':
        printInfo("You back away slowly. The chest doesn't follow.")
        return

    combatRoom(game, dungeonMap, currentFloor, effects, elite=True)
    if game.playerFledCombat or player._health <= 0:
        return

    equipment = rollDungeonEquipment(game, dungeonMap, _dungeonLevelRarityBonus(effects), minRarity=ItemRarity.RARE)
    _say("\n[cyan bold]=== The Chest's Contents ===[/cyan bold]")
    console.print(equipment)
    game.lootPool.addEquipment(equipment)
    game.lootPool.addGold(random.randint(60, 120) * dungeonMap.getRewardMultiplier())

# -- The Collector -- #
def _collectorAvailable(game) -> bool:
    return bool(game.lootPool.equipment) or len(game.lootPool.runes) >= 2

def _sellEquipment(game):
    pool = game.lootPool
    for i, equipment in enumerate(pool.equipment, 1):
        _say(f"[dim]{i}.[/dim] {equipment.name} - [gold1]{round(equipment.value * 1.2)} Gold[/gold1]")
    try:
        index = int(ask("\n[cyan]Sell which piece? (0 to cancel)\n>[/cyan] ").strip()) - 1
    except ValueError:
        return
    if 0 <= index < len(pool.equipment):
        equipment = pool.equipment.pop(index)
        pool.gold += round(equipment.value * 1.2)
        printSuccess(f"The Collector pays {round(equipment.value * 1.2)} Gold for {equipment.name}.")

def _tradeRunes(game, dungeonMap):
    pool = game.lootPool
    for i, (category, runeType) in enumerate(pool.runes, 1):
        rune = getRuneObject(category, runeType)
        _say(f"[dim]{i}.[/dim] {rune.name if rune else runeType}")
    try:
        first = int(ask("\n[cyan]First rune? (0 to cancel)\n>[/cyan] ").strip()) - 1
        second = int(ask("[cyan]Second rune?\n>[/cyan] ").strip()) - 1
    except ValueError:
        return
    if first == second or not all(0 <= i < len(pool.runes) for i in (first, second)):
        printWarning("The Collector needs two different runes.")
        return

    chosen = [pool.runes[first], pool.runes[second]]
    minLevel = max((getRuneObject(c, t).minItemLevel or 0) for c, t in chosen)
    result = rollGuaranteedRunes(dungeonMap.level, 1, minLevel=minLevel, marketSafe=True)
    if not result:
        printWarning("The Collector has nothing better to offer for these.")
        return
    for index in sorted((first, second), reverse=True):
        pool.runes.pop(index)
    pool.runes.append(result[0])
    rune = getRuneObject(*result[0])
    printSuccess(f"The Collector hands over {rune.name if rune else result[0][1]}.")

def _eventCollector(game, dungeonMap, effects, currentFloor):
    pool = game.lootPool
    _say("[cyan]A hooded figure sits behind a table of nothing. \"Show me what you've found,\" it says.[/cyan]")
    options = []
    if pool.equipment:
        options.append("Sell a piece of equipment from your haul for [gold1]120% of its value[/gold1] in Gold")
    if len(pool.runes) >= 2:
        options.append("Trade two runes from your haul for [green]one better rune[/green]")
    choice = _offer(*options)

    sellNumber = '1' if pool.equipment else None
    tradeNumber = '2' if pool.equipment else '1'
    if choice == sellNumber:
        _sellEquipment(game)
    elif choice == tradeNumber and len(pool.runes) >= 2:
        _tradeRunes(game, dungeonMap)
    else:
        printInfo("The figure shrugs and vanishes.")

# -- Cursed Brazier -- #
def _eventCursedBrazier(game, dungeonMap, effects, currentFloor):
    _say("[red]A brazier burns with a cold flame. Warm gold gleams in its coals.[/red]")
    choice = _offer("Reach in: [green]+40% Gold[/green], but [red]Rest Sites no longer heal anything[/red] for the rest of the dungeon")
    if choice == '1':
        _addEffect(effects, 'gold', 40)
        _addEffect(effects, 'rest_heal_multiplier', -1.0)
        printSuccess("The flame takes your warmth and pays you in gold.")
    else:
        printInfo("You keep your hands to yourself.")

# -- Pact of Blood -- #
def _eventPactOfBlood(game, dungeonMap, effects, currentFloor):
    _say("[dark_red]A contract written in something that was once red. The terms are short.[/dark_red]")
    choice = _offer("Sign: [green]you deal 20% increased damage[/green], but [red]you take 15% more damage[/red] for the rest of the dungeon")
    if choice == '1':
        applyPlayerStat(game.player, 'increased_damage', 20)
        applyPlayerStat(game.player, 'less_damage_taken', -15)
        printSuccess("The ink dries. You feel stronger, and more fragile.")
    else:
        printInfo("You leave the contract unsigned.")

# -- Hunter's Mark -- #
def _eventHuntersMark(game, dungeonMap, effects, currentFloor):
    _say("[bold red]A wall of carved tallies, and one empty space left for you.[/bold red]")
    choice = _offer("Make your mark: the next Elite you face has [red]30% more health[/red], but [green]all its spoils (except equipment) are doubled[/green]")
    if choice == '1':
        effects['hunters_mark'] = True
        printSuccess("The mark burns into your palm. Something out there has noticed.")
    else:
        printInfo("You leave the wall as you found it.")

# -- Ghostly Tithe -- #
def _tithePrice(game) -> int:
    return max(1, round(game.lootPool.gold * 0.25))

def _titheAvailable(game) -> bool:
    return game.lootPool.gold >= 20

def _eventGhostlyTithe(game, dungeonMap, effects, currentFloor):
    pool = game.lootPool
    price = _tithePrice(game)
    _say("[cyan]Pale hands hold out empty bowls. The dead are owed something.[/cyan]")
    choice = _offer(f"Pay [red]{price} Gold from your haul[/red]: [green]runes have a 35% chance to drop twice[/green] for the rest of the dungeon")
    if choice == '1':
        pool.gold -= price
        _addEffect(effects, 'rune_duplicate', 35)
        printSuccess("The bowls fill with gold, then vanish. Somewhere, something is grateful.")
    else:
        printInfo("The hands withdraw.")

# -- Warped Anvil -- #
def _anvilAvailable(game) -> bool:
    return len(game.lootPool.equipment) >= 2

def _eventWarpedAnvil(game, dungeonMap, effects, currentFloor):
    pool = game.lootPool
    _say("[yellow]An anvil bent into an impossible shape. It will make one thing better by unmaking another.[/yellow]")
    choice = _offer("Sacrifice a piece of equipment from your haul: [green]a different random piece has an affix upgraded by 1 tier[/green]")
    if choice != '1':
        printInfo("You leave the anvil to its work.")
        return

    for i, equipment in enumerate(pool.equipment, 1):
        _say(f"[dim]{i}.[/dim] {equipment.name}")
    try:
        index = int(ask("\n[cyan]Sacrifice which piece? (0 to cancel)\n>[/cyan] ").strip()) - 1
    except ValueError:
        return
    if not 0 <= index < len(pool.equipment):
        return

    sacrificed = pool.equipment.pop(index)
    candidates = random.sample(pool.equipment, len(pool.equipment))
    for target in candidates:
        if upgradeAffixes(target):
            printSuccess(f"{sacrificed.name} is unmade. {target.name} gleams.")
            console.print(target)
            return
    pool.equipment.append(sacrificed) # nothing could be upgraded, so nothing is taken
    printWarning("None of your equipment has anything left to give. The anvil gives back what you offered.")

# -- Echoing Hall -- #
def _eventEchoingHall(game, dungeonMap, effects, currentFloor):
    _say("[magenta]A hall of mirrors that remember everything you do, and want to do it again.[/magenta]")
    choice = _offer("Call out: the next 2 fights have [red]+1 enemy[/red], but [green]all their spoils (except equipment) are doubled[/green]")
    if choice == '1':
        _addEffect(effects, 'echo_combats', 2)
        printSuccess("Your voice comes back from every direction.")
    else:
        printInfo("You walk through in silence.")

# -- Withering Font -- #
def _eventWitheringFont(game, dungeonMap, effects, currentFloor):
    _say("[green]A stone font brims with pale water. Drinking it feels like forgetting how to be whole.[/green]")
    choice = _offer("Drink: [red]-15% maximum health[/red] for the rest of the dungeon, but [green]+30% Experience Gained and Rest Sites are 50% more effective[/green]")
    if choice == '1':
        applyPlayerStat(game.player, 'increased_health', -15)
        _addEffect(effects, 'experience', 30)
        _addEffect(effects, 'rest_heal_multiplier', 0.5)
        printSuccess("The water is cold, and so are you. You feel wiser.")
    else:
        printInfo("You leave the water to still itself.")

# each entry: (event, whether it can happen right now)
EVENTS: List[tuple] = [
    (_eventGamblersAltar, None),
    (_eventBloodiedIdol, None),
    (_eventRiftTear, None),
    (_eventMimicChest, None),
    (_eventCollector, _collectorAvailable),
    (_eventCursedBrazier, None),
    (_eventPactOfBlood, None),
    (_eventHuntersMark, None),
    (_eventGhostlyTithe, _titheAvailable),
    (_eventWarpedAnvil, _anvilAvailable),
    (_eventEchoingHall, None),
    (_eventWitheringFont, None),
]

def eventRoom(game, dungeonMap, currentFloor: int, effects: Dict):
    clearScreen()
    printHeader("???")
    available = [event for event, condition in EVENTS if condition is None or condition(game)]
    random.choice(available)(game, dungeonMap, effects, currentFloor)
    pause()
