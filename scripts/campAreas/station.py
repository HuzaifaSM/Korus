from typing import Dict
from scripts.styles import console, printWarning, pause, displayResourceCost, printError, printSuccess
from scripts.player_classes.base import Player
from scripts.events.bus import bus
from scripts.events.worldEvents import StationUpgraded
from scripts.input.inputProvider import ask

class Station:
    maxLevel: int = 5

    def __init__(self, player: Player, name: str):
        self.player = player
        self.name = name
        self.level = 0
        self.resourcesNeeded = self._getUpgradeRequirements()[self.level + 1] if self._isLevelImplemented(self.level + 1) else {}

    def _getUpgradeRequirements(self) -> Dict[int, Dict]:
        """rewrite per station"""
        return {
            1: {},
            2: {},
            3: {},
            4: {},
            5: {}
        }

    def _isLevelImplemented(self, level: int) -> bool:
        if level > self.maxLevel:
            return False
        required = self._getUpgradeRequirements().get(level)
        if required is None:
            return False
        return required.get('description') is not None

    def formatUpgradeRequirements(self) -> str:
        nextLevel = self.level + 1
        if self._isLevelImplemented(nextLevel):
            lines = []
            for resource, amount in self._getUpgradeRequirements().get(self.level + 1, {}).items():
                if resource == 'description':
                    continue
                elif resource == 'gold':
                    playerResource = self.player._gold
                elif resource == 'level':
                    playerResource = self.player._level
                else:
                    playerResource = self.player._inventory.get(resource, 0)
                sign = "[success]✓[/success]" if playerResource >= amount else "[error]✗[/error]"
                lines.append(f"{playerResource}/{amount} {resource.replace('_', ' ').title()} {sign}")
            return " | ".join(lines)
        return " | [dim bold]Max Level[/dim bold]"

    def upgrade(self) -> bool:
        nextLevel = self.level + 1
        if not self._isLevelImplemented(nextLevel):
            printWarning(f"{self.name} is already at max level.")
            pause()
            return False

        required = self._getUpgradeRequirements()[self.level + 1]
        
        console.print(f"\n[cyan]Upgrade {self.name} to level {self.level + 1}?[/cyan]")
        console.print(f"[bold]Required Resources:[/bold]")

        costTable = displayResourceCost(required, self.player._inventory, self.player._gold, self.player._level)
        console.print(costTable)
        description = required.get('description', '')
        console.print(description)

        confirm = ask("\n[bold]Proceed with upgrade? (y/n): [/bold]").strip().lower()
        if confirm != 'y':
            return False
        
        # Check if player has all resources
        for resource, amount in required.items():
            if resource in ['description', 'gold', 'level']:
                continue
            if not self.player.hasItem(resource, amount):
                printError(f"Missing {amount}x {resource}")
                pause()
                return False
        if self.player._gold < required.get('gold', 0):
            printError(f"Not enough Gold. You have {self.player._gold} / {required.get('gold', 0)} Gold.")
            pause()
            return False
        if self.player._level < required.get('level', 0):
            printError(f"Not high enough level. You must be level {required.get('level', 0)}, you are Level {self.player._level}.")
            pause()
            return False

        # Remove resources
        for resource, amount in required.items():
            if resource in ['description', 'level']:
                continue
            elif resource == 'gold':
                self.player._gold -= amount
            else:
                self.player.removeItem(resource, amount)

        self.level += 1
        self.resourcesNeeded = self._getUpgradeRequirements()[self.level + 1] if self._isLevelImplemented(self.level + 1) else {}
        bus.emit(StationUpgraded(self.player, self.name, self.level))
        printSuccess(f"\n{self.name} has been upgraded to level {self.level}!")
        pause()
        return True

    def _serialise(self):
        return {
            "name": self.name,
            "resourcesNeeded": self.resourcesNeeded,
            "level": self.level,
        }