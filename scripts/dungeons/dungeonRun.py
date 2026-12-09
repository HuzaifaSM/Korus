from typing import Optional

from ..styles import console, clearScreen, printHeader, printSeparator, pause, printWarning, printSuccess
from .mapGraph import DungeonMapGraph, RoomType
from .events import eventRoom
from .loot import BASE_RETREAT_FRACTION, DungeonDefeat, DungeonLootPool
from .modifiers import rollDungeonModifiers, aggregateEffects, clearPlayerStats
from .rooms import combatRoom, bossRoom, restRoom, merchantRoom, treasureRoom
from ..events.bus import bus
from ..events.events import Narration
from scripts.input.inputProvider import ask

# graph width/path-count scale with tier - higher tier dungeons are wider (more choice per floor)
WIDTH_BY_TIER = {1: 4, 2: 4, 3: 5, 4: 5, 5: 6}
PATHS_BY_TIER = {1: 4, 2: 5, 3: 5, 4: 6, 5: 7}

class DungeonRun:
    def __init__(self, game, dungeonMap):
        self.game = game
        self.dungeonMap = dungeonMap
        self.modifiers = rollDungeonModifiers(dungeonMap.tier)
        self.effects = aggregateEffects(self.modifiers)

        tier = min(5, max(1, dungeonMap.tier))
        self.graph = DungeonMapGraph(dungeonMap.floorCount, WIDTH_BY_TIER[tier], PATHS_BY_TIER[tier])

        self.pool = DungeonLootPool(game, self.effects, dungeonMap.level)

        self.currentNodeId: Optional[str] = None
        self.retreated = False
        self.completed = False
        self.defeated = False

    @property
    def retreatFraction(self) -> float:
        return min(1.0, BASE_RETREAT_FRACTION + self.effects.get('retreat_keep', 0) / 100)

    def _showModifiers(self):
        printSeparator()
        bus.emit(Narration("[gold1]Dungeon Modifiers:[/gold1]"))
        for mod in self.modifiers:
            colour = 'success' if mod.modType == 'positive' else 'warning'
            bus.emit(Narration(f"  [{colour}]- {mod.description}[/{colour}]"))
        printSeparator()

    def _chooseStart(self) -> str:
        clearScreen()
        printHeader(f"{self.dungeonMap.displayName} - Entrance")
        self._showModifiers()
        console.print(self.graph.render(entranceNumbers=True))
        console.print(self.graph.renderKey())
        bus.emit(Narration("\n[cyan]Choose your entrance:[/cyan]"))
        for i, nodeId in enumerate(self.graph.startNodeIds, 1):
            bus.emit(Narration(f"  [dim]{i}.[/dim] {self.graph.nodes[nodeId].roomType.value.title()}"))

        while True:
            choice = ask("\n[cyan]>[/cyan] ").strip()
            try:
                index = int(choice) - 1
                if 0 <= index < len(self.graph.startNodeIds):
                    return self.graph.startNodeIds[index]
            except ValueError:
                pass
            printWarning("Invalid choice!")

    def _chooseNext(self, node) -> Optional[str]:
        clearScreen()
        printHeader(self.dungeonMap.displayName)
        choices = {} if self.game.playerFledCombat else {nodeId: str(i) for i, nodeId in enumerate(node.connections, 1)}
        console.print(self.graph.render(currentNodeId=node.id, choices=choices))
        console.print(self.graph.renderKey())
        bus.emit(Narration(f"\n[gold1]Haul:[/gold1] {self.pool.summary()}"))
        if not self.game.playerFledCombat:
            bus.emit(Narration("\n[cyan]Where next?[/cyan]"))
            for i, nodeId in enumerate(node.connections, 1):
                bus.emit(Narration(f"  [dim]{i}.[/dim] {self.graph.nodes[nodeId].roomType.value.title()}"))
        bus.emit(Narration(f"  [dim]0.[/dim] [red]Retreat:[/red] [dim]You keep {round(self.retreatFraction * 100)}% of the haul, this map is consumed[/dim]"))

        while True:
            choice = ask("\n[cyan]>[/cyan] ").strip()
            try:
                choice = int(choice)
            except ValueError:
                printWarning("Invalid choice!")
                continue
            if choice == 0 or self.game.playerFledCombat:
                return None
            index = choice - 1
            if 0 <= index < len(node.connections):
                return node.connections[index]
            printWarning("Invalid choice!")

    def _runRoom(self, node):
        currentFloor = node.floor
        if node.roomType == RoomType.COMBAT:
            combatRoom(self.game, self.dungeonMap, currentFloor, self.effects)
        elif node.roomType == RoomType.ELITE:
            combatRoom(self.game, self.dungeonMap, currentFloor, self.effects, elite=True)
        elif node.roomType == RoomType.REST:
            restRoom(self.game, self.dungeonMap, self.effects)
        elif node.roomType == RoomType.MERCHANT:
            merchantRoom(self.game, self.dungeonMap)
        elif node.roomType == RoomType.TREASURE:
            treasureRoom(self.game, self.dungeonMap, self.effects)
        elif node.roomType == RoomType.EVENT:
            eventRoom(self.game, self.dungeonMap, currentFloor, self.effects)
        elif node.roomType == RoomType.BOSS:
            bossRoom(self.game, self.dungeonMap, currentFloor, self.effects)

    def start(self):
        """Caller is responsible for removing the DungeonMap from the player's held maps
        BEFORE calling this - the map is spent the moment the player steps in, win or retreat."""
        self.game.lootPool = self.pool
        try:
            node = self.graph.nodes[self._chooseStart()]

            while True:
                self.currentNodeId = node.id
                self._runRoom(node)
                node.completed = True

                if node.roomType == RoomType.BOSS:
                    self.completed = True
                    break

                nextId = self._chooseNext(node)
                if nextId is None:
                    self.retreated = True
                    break
                node = self.graph.nodes[nextId]
        except DungeonDefeat:
            self.defeated = True
            self._recoverFromDefeat()
        finally:
            self.game.lootPool = None
            clearPlayerStats(self.game.player)

        clearScreen()
        if self.defeated:
            printHeader("Defeated")
            printWarning("You were dragged out of the dungeon, and everything you found was lost.")
            self.pool.clear()
        elif self.completed:
            printHeader("Dungeon Complete!")
            printSuccess(f"{self.dungeonMap.displayName} has been cleared.")
            self.pool.payOut(1.0)
        else:
            printHeader("Retreated")
            printSuccess(f"You made it out with {round(self.retreatFraction * 100)}% of everything you found along the way.")
            self.pool.payOut(self.retreatFraction)
        bus.emit(Narration("[dim]This map has been consumed.[/dim]"))
        pause()

    def _recoverFromDefeat(self):
        """a death in a dungeon isn't the end of the run: the fight is abandoned and the player wakes up at camp, badly hurt"""
        player = self.game.player
        self.game.combatManager.endBattle()
        player.onCombatEnd()
        player._mythicDispatch('onCombatEnd')
        player._health = max(1, round(player._maxHealth * 0.25))
