import random
from typing import Dict

from ..styles import (
    console, clearScreen, printHeader, printSeparator, pause,
    printWarning, printSuccess, printError
)
from ..enemies.enemy import createEnemy, rollEncounterClasses, EnemyRarity
from ..items.equipment import Equipment
from ..items.bases import EQUIPMENT_SLOTS
from ..items.equipmentFactory import EquipmentFactory
from ..items.items import rollRarity, RESOURCES, ItemRarity
from .loot import prepareShopPiece
from .modifiers import applyEnemyModifiers
from .bosses import createBossEncounter
from ..events.bus import bus
from ..events.events import Narration
from scripts.input.inputProvider import ask

SHOP_MIN_RARITY = ItemRarity.RARE
SHOP_FEATURED_PRICE_MULTIPLIER = 1.75
HUNTERS_MARK_HEALTH = 30 # % more health on the marked elite
ECHO_EXTRA_ENEMIES = 1

def rollDungeonEquipment(game, dungeonMap, rarityBonus: float = 0.0, minRarity: ItemRarity = None) -> Equipment:
    """a piece of equipment at the dungeon's level, for rooms and events that hand one out directly"""
    player = game.player
    rarity = rollRarity(dungeonMap.level, dungeonMap.getRewardMultiplier() * (1 + rarityBonus))
    if minRarity is not None and rarity < minRarity:
        rarity = minRarity
    if rarity == ItemRarity.BLANK:
        return EquipmentFactory.createBlank(dungeonMap.level, 'any', player.className, player._name)
    return EquipmentFactory.create(dungeonMap.level, 'any', rarity, player.className, player._name)

def combatRoom(game, dungeonMap, currentFloor: int, effects: Dict, elite: bool = False):
    player = game.player
    pool = game.lootPool
    clearScreen()
    printHeader("Elite Encounter" if elite else "Combat Encounter")

    numEnemies = random.randint(2, 3 + dungeonMap.tier // 2) + int(effects.get('extra_enemies', 0))
    difficulty = dungeonMap.getDifficultyMultiplier() * (1.3 if elite else 1.0)
    rarityBonus = effects.get('item_rarity', 0) / 100
    quantityBonus = effects.get('item_quantity', 0) / 100
    enemyLevel = dungeonMap.level + int(effects.get('enemy_level', 0))

    fightEffects = dict(effects) # lets events change this one fight without touching the dungeon's modifiers
    rewardMultiplier = 1

    if effects.get('echo_combats', 0) > 0:
        effects['echo_combats'] -= 1
        numEnemies += ECHO_EXTRA_ENEMIES
        rewardMultiplier = 2
        bus.emit(Narration("[magenta]The hall echoes: more enemies answer the call, and the spoils will be doubled.[/magenta]"))

    if elite and effects.get('hunters_mark'):
        effects['hunters_mark'] = False
        fightEffects['enemy_health'] = fightEffects.get('enemy_health', 0) + HUNTERS_MARK_HEALTH
        rewardMultiplier = 2
        bus.emit(Narration("[bold red]The Hunter's Mark burns on this one: tougher, but the spoils will be doubled.[/bold red]"))

    enemies = []
    for enemyClass in rollEncounterClasses(numEnemies):
        enemy = createEnemy(enemyLevel, difficulty, rarityBonus, quantityBonus, player.className, player._name,
                             enemyClass=enemyClass, groupSize=numEnemies, playerLevel=player._level,
                             forcedRarity=EnemyRarity.EPIC if elite else None,
                             enemyRarityBonus=player._stats['Bonuses']['enemy_rarity'] / 100)
        applyEnemyModifiers(enemy, fightEffects, currentFloor)
        enemy._health = enemy._maxHealth
        enemies.append(enemy)

    pool.rewardMultiplier = rewardMultiplier
    try:
        game.startCombat(enemies, affectsOverworldProgression=False)
    finally:
        pool.rewardMultiplier = 1

def bossRoom(game, dungeonMap, currentFloor: int, effects: Dict):
    player = game.player
    clearScreen()
    printHeader("Boss Encounter")

    difficulty = dungeonMap.getDifficultyMultiplier() * 1.4
    rarityBonus = effects.get('item_rarity', 0) / 100
    quantityBonus = effects.get('item_quantity', 0) / 100
    enemyLevel = dungeonMap.level + int(effects.get('enemy_level', 0))

    enemies, template = createBossEncounter(enemyLevel, dungeonMap.tier, difficulty, rarityBonus, quantityBonus,
                                             player.className, player._name, effects, currentFloor,
                                             enemyRarityBonus=player._stats['Bonuses']['enemy_rarity'] / 100)

    bus.emit(Narration(f"[bold gold1]{template['name']}[/bold gold1]"))
    bus.emit(Narration(f"[dim]{template['title']}[/dim]"))
    if len(enemies) > 1:
        bus.emit(Narration(f"[warning]...accompanied by {len(enemies) - 1} lesser threat(s).[/warning]"))
    pause()

    game.startCombat(enemies, affectsOverworldProgression=False)

    for dropSpec in effects.get('guaranteed_drops', []):
        minRarity = ItemRarity.numToRarity({'common': 1, 'uncommon': 2, 'rare': 3, 'epic': 4, 'legendary': 5}.get(dropSpec.get('minRarity', 'legendary'), 5))
        for _ in range(dropSpec.get('count', 1)):
            equipment = rollDungeonEquipment(game, dungeonMap, minRarity=minRarity)
            bus.emit(Narration(f"\n[cyan bold]=== Guaranteed Drop ===[/cyan bold]"))
            console.print(equipment)
            game.lootPool.addEquipment(equipment)
    if effects.get('guaranteed_drops'):
        pause()

def restRoom(game, dungeonMap, effects: Dict):
    player = game.player
    clearScreen()
    printHeader("Rest Site")

    multiplier = max(0.0, 1 + effects.get('rest_heal_multiplier', 0))
    healPercent = 0.4 * multiplier
    healAmount = round(player._maxHealth * healPercent)

    if healAmount > 0:
        bus.emit(Narration("[green]A quiet spot, safe enough to catch your breath.[/green]"))
        player.heal(healAmount, reason="dungeon rest site")
    else:
        printWarning("This rest site has been drained of whatever once made it safe. It does nothing.")
    player._stamina = player._maxStamina
    pause()

def _rollShopRarity(level: int, rewardMultiplier: float) -> ItemRarity:
    rarity = rollRarity(level, rewardMultiplier)
    if rarity in (ItemRarity.MYTHIC, ItemRarity.BLANK): # a shop never sells anything a normal drop at this level couldn't beat
        rarity = ItemRarity.LEGENDARY
    if rarity < SHOP_MIN_RARITY:
        rarity = SHOP_MIN_RARITY
    return rarity

def _buildShopStock(game, dungeonMap) -> list:
    """3-4 pieces, rare or better, every affix slot filled and leaning towards higher tiers. At most one of them
    (the featured piece) is also pushed a tier up on every affix and has its values rolled twice, with entropy at 0"""
    player = game.player
    tier = dungeonMap.tier
    stock = []

    for _ in range(random.randint(3, 4)):
        rarity = _rollShopRarity(dungeonMap.level, dungeonMap.getRewardMultiplier())
        equipment = EquipmentFactory.create(dungeonMap.level, random.choice(EQUIPMENT_SLOTS), rarity, player.className, player._name,
                                            fillAffixes=True, tierBiasBonus=0.05 + 0.03 * tier)
        stock.append({'equipment': equipment, 'featured': False})

    if random.random() < 0.2 + 0.06 * tier: # tier 1: 26%, tier 5: 50%
        featured = random.choice(stock)
        featured['featured'] = True
        prepareShopPiece(featured['equipment'])

    for entry in stock:
        price = entry['equipment'].value * random.uniform(4.5, 6.5)
        entry['price'] = int(price * (SHOP_FEATURED_PRICE_MULTIPLIER if entry['featured'] else 1))
    return stock

def merchantRoom(game, dungeonMap):
    player = game.player
    stock = _buildShopStock(game, dungeonMap)

    while stock:
        clearScreen()
        printHeader("Dungeon Merchant")
        bus.emit(Narration(f"[gold1]Your Gold:[/gold1] {player._gold}  [dim](only your own gold can be spent here)[/dim]"))
        bus.emit(Narration("[dim]Anything you buy leaves the dungeon with you, even if you retreat.[/dim]"))
        printSeparator()
        for i, entry in enumerate(stock, 1):
            equipment, price = entry['equipment'], entry['price']
            star = "[bold gold1]* Featured[/bold gold1] " if entry['featured'] else ""
            bus.emit(Narration(f"[dim]{i}.[/dim] {star}{equipment.name} - [gold1]{price} Gold[/gold1]"))
            console.print(equipment)
        bus.emit(Narration("[dim]0.[/dim] Leave"))

        choice = ask("\n[cyan]>[/cyan] ").strip()
        try:
            choice = int(choice)
        except ValueError:
            printError("Invalid input!")
            pause()
            continue

        if choice == 0:
            return
        index = choice - 1
        if not (0 <= index < len(stock)):
            printError("Invalid choice!")
            pause()
            continue

        equipment, price = stock[index]['equipment'], stock[index]['price']
        if player._gold < price:
            printWarning("Not enough gold!")
            pause()
            continue

        player._gold -= price
        game.lootPool.addSecured(equipment)
        printSuccess(f"Purchased {equipment.name}! It will leave the dungeon with you.")
        stock.pop(index)
        pause()

def treasureRoom(game, dungeonMap, effects: Dict):
    pool = game.lootPool
    clearScreen()
    printHeader("Treasure Room")

    rarityBonus = effects.get('item_rarity', 0) / 100
    quantityBonus = effects.get('item_quantity', 0) / 100

    pool.addGold(random.randint(40, 90) * dungeonMap.getRewardMultiplier() * (1 + rarityBonus))

    for _ in range(random.randint(2, 3)):
        resource = random.choice(list(RESOURCES.keys()))
        pool.addResource(resource, random.randint(4, 12) * dungeonMap.getRewardMultiplier() * (1 + quantityBonus))

    if random.random() < 0.6:
        equipment = rollDungeonEquipment(game, dungeonMap, rarityBonus)
        console.print(equipment)
        pool.addEquipment(equipment)

    pause()
