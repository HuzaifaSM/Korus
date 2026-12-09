from os import remove, path
import time
from typing import List, Optional, Dict
from sys import exit
import random
import subprocess
from rich import box
from rich.console import Group
from rich.table import Table

from scripts.player import Player, selectClass, deserialisePlayer
from scripts.enemies.enemy import Enemy, createEnemy, rollEncounterClasses
from scripts.entities import SIGIL_SLOTS
from scripts.combat import CombatManager
from scripts.runeDrops import rollGuaranteedRunes
from scripts.camp import Camp
from scripts.files import save, load, deleteSave, addToDeathLog, logCrash, undoLastOperation, checkForSaves, displayExistingSaves, _saveFilePath
from scripts.accounts import listAccounts, createAccount, deleteAccountAndSaves, strandSave, loadAccount, STRANDED_ACCOUNT_ID
from scripts.settings import loadSettings, setLastUsedAccountId
from scripts.debug import Debugger
from scripts.difficulty import Difficulty, setActiveDifficulty
from scripts.help import Help
from scripts.items.equipment import peekNextEquipmentId, setNextEquipmentId
from scripts.dungeons.dungeonRun import DungeonRun
from scripts.dungeons.loot import DungeonDefeat
from scripts.korusFeedClient import ensureServerRunning, isServerRunning, listenForFeedEvents
from scripts.paths import rootPath
from scripts.presenters import installDefaultPresenters
from scripts.items.marketEffects import installMarketEffects
from scripts.events.bus import bus
from scripts.events.events import Narration
from scripts.events.worldEvents import BattleWon, EnemyKilled

from scripts.styles import (
    console, printHeader, printSeparator, pause, clearScreen,
    printWarning, printError, printInfo, printSuccess,
    displayDeath, displayVictory,
    createAbilityTables, createCombatStatusTable, createTurnOrderStrip, createEnemyPreview,
    ReturnToMainMenu, GoToSaveMenu, checkGlobalCommand
)
from scripts.input.inputProvider import ask

AREA_LEVEL_SCALING_START_LEVEL = 50 # area level free-climbs on battles won only once the player reaches this level
AREA_LEVEL_LEVEL_STEP = 5 # below that level, area level instead rises by 1 every this many player levels

class Game:
    def __init__(self):
        self.player: Optional[Player] = None
        self.combatManager = CombatManager()
        self.debugAllowed = False
        self.areaLevel = 1
        self.battlesWon = 0
        self.lootPool = None # a DungeonLootPool for as long as a dungeon run is under way
        self.debugger = Debugger(self)
        self.help = Help()

        self.difficulty = Difficulty.NORMAL
        self.hardcoreMode = False
        self.saveNum: Optional[int] = None
        self.accountId: Optional[str] = None
        self.accountName: Optional[str] = None

    @property
    def difficulty(self) -> Difficulty:
        return self._difficulty

    @difficulty.setter
    def difficulty(self, value: Difficulty):
        self._difficulty = value
        setActiveDifficulty(value)

    def _serialise(self):
        return {
            'debugAllowed': self.debugAllowed,
            'areaLevel': self.areaLevel,
            'battlesWon': self.battlesWon,
            'difficulty': self.difficulty.value,
            'hardcoreMode': self.hardcoreMode,
            'saveNum': self.saveNum,
            'accountId': self.accountId,
            'nextEquipmentID': peekNextEquipmentId()
        }

    def deserialise(self, data: Dict):
        self.debugAllowed = data.get('debugAllowed', False)
        self.areaLevel = data.get('areaLevel', 1)
        self.battlesWon = data.get('battlesWon', 0)
        difficulty = data.get('difficulty', 'normal')
        self.difficulty = Difficulty(difficulty)
        self.hardcoreMode = data.get('hardcoreMode', False)
        self.saveNum = data.get('saveNum')
        self.accountId = data.get('accountId')
        setNextEquipmentId(data.get('nextEquipmentID', 1))

    def accountScreen(self) -> bool:
        while True:
            clearScreen()
            printHeader("Select Account")
            accounts = listAccounts()
            if accounts:
                console.print("\n[bold cyan]Existing Accounts:[/bold cyan]")
                for i, (accountId, name) in enumerate(accounts, 1):
                    console.print(f"[dim]{i}.[/dim] {name}")
            else:
                console.print("\n[dim]No accounts yet.[/dim]")

            console.print("\n[dim]N.[/dim] [green]Create New Account[/green]")
            if accounts:
                console.print("[dim]D.[/dim] [orange1]Delete an Account[/orange1]")
            console.print("[dim]S.[/dim] [yellow]Browse Stranded Saves[/yellow] [dim](saves whose accounts were deleted)[/dim]")
            console.print("[dim]0.[/dim] [red]Exit[/red]")

            choice = ask("\n[cyan]>[cyan] ").strip().lower()

            if choice == '0':
                return False
            elif choice == 'n':
                if self._createAccountFlow():
                    return True
                return False
            elif choice == 'd' and accounts:
                self._deleteAccountFlow(accounts)
                continue
            elif choice == 's':
                self._selectAccount(STRANDED_ACCOUNT_ID)
                return True
            else:
                try:
                    index = int(choice) - 1
                except ValueError:
                    printWarning("Invalid input!")
                    pause()
                    continue
                if 0 <= index < len(accounts):
                    accountId, name = accounts[index]
                    self._selectAccount(accountId)
                    return True
                printWarning("Invalid choice!")
                pause()

    def _selectAccount(self, accountId: Optional[str]):
        self.accountId = accountId
        self.accountName = self._accountDisplayName(accountId)
        setLastUsedAccountId(accountId)

    def _accountDisplayName(self, accountId: Optional[str]) -> str:
        if accountId is None:
            return "Unasasigned Saves"
        if accountId == STRANDED_ACCOUNT_ID:
            return "Stranded Saves"
        account = loadAccount(accountId)
        return account.name if account else "(Unknown Account)"

    def _createAccountFlow(self) -> bool:
        clearScreen()
        printHeader("Create New Account")
        name = ask("[cyan]Account name (blank to cancel):\n>[cyan] ").strip()
        if not name:
            return False
        account = createAccount(name)
        printSuccess(f"\nAccount '{name}' created.")
        pause()
        self._selectAccount(account.accountId)
        return True

    def _deleteAccountFlow(self, accounts):
        clearScreen()
        printHeader("Delete an Account")
        for i, (accountId, name) in enumerate(accounts, 1):
            console.print(f"[dim]{i}.[/dim] {name}")
        choice = ask("\n[cyan]Select an Account to delete (0 to cancel):\n>[/cyan] ").strip()

        try:
            index = int(choice) - 1
        except ValueError:
            printWarning("Invalid input!")
            pause()
            return

        if index == -1:
            return
        if not (0 <= index < len(accounts)):
            printWarning("Invalid choice!")
            pause()
            return

        accountId, name = accounts[index]
        printWarning(f"\nDelete account '{name}'? All saves linked to this account will also be deleted. (y/n)")
        confirm = ask("[cyan]> [/cyan]").strip().lower()

        if confirm != 'y':
            return

        strandingCurrent = self.player is not None and self.accountId == accountId
        if strandingCurrent and self.saveNum is not None:
            strandSave(self.saveNum, accountId)

        deleteAccountAndSaves(accountId, keepSaveNum=self.saveNum if strandingCurrent else None)
        printSuccess(f"Account '{name}' deleted.")

        if strandingCurrent:
            self.player._accountId = STRANDED_ACCOUNT_ID
            self._selectAccount(STRANDED_ACCOUNT_ID)
            printWarning("Your current character was part of the deleted account and has been moved to Stranded Saves.")
            printWarning("You must create or select a new account for it, otherwise you will no longer be able to access the Account Stash feature on this save file.")
        elif self.accountId == accountId:
            self.accountId = None
            self.accountName = None
        pause()

    def titleScreen(self):
        settings = loadSettings()
        if 'lastUsedAccountId' in settings:
            accountId = settings['lastUsedAccountId']
            validAccount = accountId is None or accountId == STRANDED_ACCOUNT_ID or loadAccount(accountId) is not None
            if validAccount:
                self.accountId = accountId
                self.accountName = self._accountDisplayName(accountId)
            elif not self.accountScreen():
                printSuccess("\nThank you for playing!")
                exit()
        elif not self.accountScreen():
            printSuccess("\nThank you for playing!")
            exit()

        while True:
            clearScreen()
            printHeader("Welcome, Traveller, to Korus.")

            console.print("\n[bold cyan]Main Menu[/bold cyan]")
            console.print("[dim]0.[/dim] [red]Exit[/red]")
            console.print("[dim]1.[/dim] [green]New Game[/green]")
            console.print("[dim]2.[/dim] [cyan]Load Game[/cyan]")
            console.print("[dim]3.[/dim] [yellow]Switch Account[/yellow]")
            console.print("[dim]4.[/dim] [magenta]Tutorial[/magenta]")
            console.print()
            if isServerRunning():
                console.print("[dim green]Korus Feed Server Running. Link: http://localhost:8080 [/dim green]")

            choice = ask("[cyan]Choose an option:\n> [/cyan]").strip()

            if choice == 'skip':
                self.difficulty = Difficulty.NORMAL
                self.hardcoreMode = False
                name = "The Hero"
                self.player = selectClass(name, True)
                self.camp = Camp(self.player)
                if not self.mainMenu():
                    break

            try:
                choice = int(choice)
                match choice:
                    case 0:
                        printSuccess("\nThank you for playing!")
                        exit()
                    case 1:
                        self.newGame()
                        if not self.mainMenu():
                            break
                    case 2:
                        if self.loadFromTitleScreen():
                            if not self.mainMenu():
                                break
                    case 3:
                        if not self.accountScreen():
                            printSuccess("\nThank you for playing!")
                            exit()
                    case 4:
                        self.tutorial()
                    case _:
                        printWarning("Invalid choice!")
                        pause()
            except ValueError:
                printWarning("Please enter a number!")
                pause()

    def tutorial(self):
        from scripts.tutorial import runTutorial
        runTutorial(self)

    def loadFromTitleScreen(self) -> bool:
        clearScreen()
        printHeader("Load Game")

        if not checkForSaves(self.accountId):
            printWarning("No files found!")
            pause()
            return False

        try:
            saves = displayExistingSaves(self.accountId)

            if not saves:
                printWarning("No saves found.")
                pause()
                return False

            console.print("[dim]0.[/dim] [red]Cancel[/red]\n")

            saveNum = ask("[cyan]Enter save number to load:\n> [/cyan]").strip()

            if saveNum == '0':
                return False

            data = load(saveNum, self.accountId)
            if data:
                self.player = deserialisePlayer(data['player'])
                self.camp = Camp(self.player)
                self.camp.deserialiseAll(data['camp'], self.player)
                self.deserialise(data['game'])

                try:
                    self.saveNum = int(saveNum)
                except ValueError:
                    pass

                printSuccess(f"Save {saveNum} loaded Successfully!")
                pause()
                return True
            else:
                return False
        except Exception as e:
            printError(f"Error loading saves: {e}")
            pause()
            return False

    def newGame(self):
        clearScreen()
        printHeader("New Game")

        self.player = selectClass()

        console.print("\n[cyan]What are you called?[/cyan]")
        name = ask("[bold cyan]>[/bold cyan] ").strip()
        if not name:
            name = "The Hero"

        self.player._name = name
        self.selectDifficulty()
        self.player._accountId = self.accountId
        self.camp = Camp(self.player)
        console.print(f"\n[success]The journey of {name} begins.[/success]")

        console.print(f"\n[info]Difficulty:[/info] {self.difficulty.getDisplayName()}")
        if self.hardcoreMode:
            console.print("[bold red]⚠️  HARDCORE MODE ACTIVE - Save will be deleted on death! ⚠️[/bold red]")

        pause()

    def selectDifficulty(self):
        while True:
            clearScreen()
            printHeader("Select Difficulty")

            console.print("\n[bold cyan]=== Difficulty Options ===[/bold cyan]\n")
            for i, diff in enumerate(Difficulty, 1):
                console.print(f"[dim]{i}.[/dim] {diff.getDisplayName()}")
                console.print(f"    [dim]{diff.getDescription()}[/dim]\n")

            choice = ask(f"[cyan]Choose a difficulty (1-{len(Difficulty)}):\n> [/cyan]")
            try:
                index = int(choice) - 1
                if 0 <= index < len(Difficulty):
                    self.difficulty = list(Difficulty)[index]

                    console.print(f"\n[info]Selected:[/info] {self.difficulty.getDisplayName()}")
                    console.print("\n[bold yellow]=== Hardcore Mode ===[/bold yellow]")
                    console.print("[dim]In Hardcore Mode, your save file will be permanently deleted if you die.[/dim]")
                    console.print("[bold warning]This cannot be changed once the game starts.[/bold warning]")
                    
                    hardcore = ask("\n[warning]Enable Hardcore Mode? (y/N):[/warning]\n> ").strip().lower()
                    self.hardcoreMode = (hardcore == 'y')

                    if self.hardcoreMode:
                        confirm = ask("\n[bold red]Are you sure? Your save will be deleted on death. (y/N):[/bold red]\n> ").strip().lower()
                        if confirm != 'y':
                            self.hardcoreMode = False
                            console.print("[info]Hardcore mode disabled.[/info]")

                    return
                else:
                    printWarning("Invalid choice!")
            except ValueError:
                printWarning("Please enter a number!")

    def changeDifficulty(self):
        clearScreen()
        printHeader("Change Difficulty")
        
        console.print(f"\n[info]Current Difficulty:[/info] {self.difficulty.getDisplayName()}")
        if self.hardcoreMode:
            console.print("[bold red]Hardcore Mode: ACTIVE (cannot be changed)[/bold red]")
        
        console.print("\n[bold cyan]=== Select New Difficulty ===[/bold cyan]\n")
        
        for i, diff in enumerate(Difficulty, 1):
            current = " [green](Current)[/green]" if diff == self.difficulty else ""
            console.print(f"[dim]{i}.[/dim] {diff.getDisplayName()}{current}")
            console.print(f"    [dim]{diff.getDescription()}[/dim]\n")
        
        console.print("[dim]0.[/dim] [red]Cancel[/red]\n")
        
        choice = ask(f"[cyan]Choose new difficulty (1-{len(Difficulty)}, 0 to cancel):\n> [/cyan]").strip()
        
        try:
            if choice == '0':
                return
            
            index = int(choice) - 1
            if 0 <= index < len(Difficulty):
                newDifficulty = list(Difficulty)[index]
                
                if newDifficulty == self.difficulty:
                    printInfo("Difficulty unchanged.")
                else:
                    confirm = ask(f"\n[dark_red]Change difficulty to {newDifficulty.getDisplayName()}? (y/N):[/dark_red]\n> ").strip().lower()
                    if confirm == 'y':
                        self.difficulty = newDifficulty
                        printSuccess(f"Difficulty changed to {newDifficulty.getDisplayName()}!")
                    else:
                        printInfo("Difficulty unchanged.")
            else:
                printWarning("Invalid choice!")
        except ValueError:
            printWarning("Please enter a number!")
        
        pause()

    def mainMenu(self):
        while True:
            clearScreen()
            if self.player._ascendancy is None:
                printHeader(f"{self.player.formatTitledName()} - Level {self.player._level} {self.player.className}")
            else:
                printHeader(f"{self.player.formatTitledName()} - Level {self.player._level} {self.player._ascendancy} ({self.player.className})")

            leftLines = []

            dType = f"[{self.player._damageType}]{self.player._damageType.title()}[/{self.player._damageType}]"
            leftLines.append(f"[health]HP:[/health] {self.player._health}/{self.player._maxHealth} | "
                          f"[damage]DMG:[/damage] {self.player._damage} | Type: {dType} | "
                          f"[critical]Crit Chance:[/critical] {self.player.critChance*100:.0f}% | [critical]Crit Damage:[/critical] {self.player.critMulti*100:.0f}% | "
                          f"[speed]SPD:[/speed] {self.player._speed:.2f}")

            defParts = []
            if self.player.armour > 0:
                defParts.append(f"[armour]Armour:[/armour] {self.player.armour}")
            if self.player.evasion > 0:
                defParts.append(f"[evasion]Evasion:[/evasion] {self.player.evasion}")
            if self.player.energyShield > 0:
                defParts.append(f"[energy_shield]Energy Shield:[/energy_shield] {self.player.energyShield}")
            blockChance = self.player._stats['Bonuses'].get('chance_to_block', 0)
            if blockChance > 0:
                defParts.append(f"[cyan]Chance to Block:[/cyan] {blockChance}%")
            defStr = " | ".join(defParts)
            leftLines.append(defStr)

            leftLines.append(f"[xp]XP:[/xp] {self.player._xp}/{self.player._xpToNextLevel} | [gold1]Gold:[/gold1] {self.player._gold}")
            leftLines.append(f"\n[info]Area Level:[/info] {self.areaLevel} | [success]Battles Won:[/success] {self.battlesWon}")

            difficultyDisplay = self.difficulty.getDisplayName()
            if self.hardcoreMode:
                difficultyDisplay += " [bold red](HARDCORE)[/bold red]"
            leftLines.append(f"[info]Difficulty:[/info] {difficultyDisplay}")

            leftLines.append("")

            leftLines.append("[dim]0)[/dim] [red]Quit[/red]")
            leftLines.append("[dim]1)[/dim] [green]Explore[/green] [dim](Find Enemies)[/dim]")
            leftLines.append("[dim]2)[/dim] [cyan]Player Menu[/cyan]")
            leftLines.append("[dim]3)[/dim] [bright_cyan]Go to Camp[/bright_cyan]")
            leftLines.append("[dim]4)[/dim] [grey58]Options Menu[/grey58]")
            leftLines.append("[dim]5)[/dim] [gold3]View Class Details[/gold3]")
            leftLines.append(f"[dim]6)[/dim] [bold magenta]Dungeons[/bold magenta] [dim]({len(self.player.dungeonMaps)} held)[/dim]")
            leftLines.append("[dim]Save:[/dim] [purple3]Enter 'save' for the Save Menu. Enter 'qsave' to Quick Save your current save.[/purple3]")
            if self.camp.campfire.level > 0:
                leftLines.append(f"[dim]Heal[/dim] [red]Enter 'heal' to use Campfire heal[/red] [dim](Current Supplies: {self.camp.campfire.supplies})[/dim]")

            # Right column: top row = active bounties, bottom row = zone map
            bountyLines = []
            for bounty in self.camp.questBoard.activeBounties:
                bountyLines.append(f"[bold]{bounty['name']}[/bold] [dim]({min(bounty['progress'], bounty['target'])}/{bounty['target']})[/dim]")
                bountyLines.append(f"  [dim]{bounty['description']} - {bounty['creditsReward']} Credits[/dim]")
            if not bountyLines:
                bountyLines.append("[dim]No active bounties.[/dim]")
            bountyLines.insert(0, "[dim]Enter 'bounties' to open the Bounties tab[/dim]\n")

            rightTable = Table(show_header=False, box=box.SIMPLE, expand=True, padding=(0, 1))
            rightTable.add_column(ratio=1)
            rightTable.add_row(Group("[success]Active Bounties[/success]", "\n".join(bountyLines)))
            rightTable.add_row("")  # Reserved for the zone map

            menuTable = Table(show_header=False, box=box.ROUNDED, expand=True, padding=(0, 1))
            menuTable.add_column(ratio=3, vertical="top")
            menuTable.add_column(ratio=2, vertical="top")
            menuTable.add_row("\n".join(leftLines), rightTable)
            console.print(menuTable)

            choice = ask("\n[bold cyan]>[/bold cyan] ").strip()

            try:
                checkGlobalCommand(choice)
            except ReturnToMainMenu:
                continue
            except GoToSaveMenu:
                self.saveMenu()
                continue

            if choice == "":
                printWarning("Invalid input.")
                continue
            elif choice.lower() == "debug" or choice.startswith("/"):
                if self.debugAllowed:
                    auto = None
                    if choice.startswith("/"):
                        auto = choice.split("/")[1]
                    self.debugger.mainMenu(autoCommand=auto)
                    continue
                else:
                    continue
            elif choice.lower() == "data":
                console.print("\n[bold cyan]=== ALL GAME DATA ===[/bold cyan]")
                console.print(f"[red]{self._serialise()}[/red]")
                console.print(f"[green]{self.player.serialise()}[/green]")
                console.print(f"[gold1]{self.camp._serialiseAll()}[/gold1]")
                pause()
                continue
            elif choice.lower() in 'heal':
                if self.camp.campfire.level > 0:
                    self.camp.campfire.rest()
                    pause()
                    continue
            elif choice.lower() in ('bounties', 'bounty'):
                self.camp.questBoard.bountiesMenu()
                continue
            elif choice.lower() == 'qsave':
                if self.saveNum is not None:
                    save(self, self.saveNum, self.accountId, quickSave=True)
                    continue
            try:
                choice = int(choice)
                match choice:
                    case 0:
                        printSuccess("\nThank you for playing!")
                        return False
                    case 1:
                        self.explore()
                    case 2:
                        self.playerMenu()
                    case 3:
                        self.camp.mainMenu()
                    case 4:
                        self.optionsMenu()
                    case 5:
                        clearScreen()
                        printHeader("Player Class Details")
                        playerAsc = self.player._ascendancy
                        ascStr = f"[asc_{playerAsc.lower()}]{playerAsc}[/asc_{playerAsc.lower()}]\n[bold cyan]Description:[/bold cyan]\n{self.player.ascendancyDescription}\n" if playerAsc is not None else ""
                        console.print(f"[{self.player.className.lower()}]{self.player.className}[/{self.player.className.lower()}]")
                        console.print(f"[bold cyan]Description:[/bold cyan]")
                        console.print(self.player.classDescription)
                        console.print(ascStr)
                        pause()
                    case 6:
                        self.dungeonsMenu()
                    case _:
                        printError("\nInvalid choice.\n")
            except ValueError as e:
                printError(f"[ERROR] {e}")
            except ReturnToMainMenu:
                continue
            except GoToSaveMenu:
                self.saveMenu()
                continue
            pause()

    def dungeonsMenu(self):
        while True:
            clearScreen()
            printHeader("Dungeons")

            if not self.player.dungeonMaps:
                printWarning("You aren't holding any Dungeon Maps. Defeated enemies can drop them, starting from level 10.")
                pause()
                return

            printSeparator()
            for i, dungeonMap in enumerate(self.player.dungeonMaps, 1):
                console.print(f"[dim]{i}.[/dim] {dungeonMap.styledName} [dim](Level {dungeonMap.level}, {dungeonMap.floorCount} Floors)[/dim]")
            console.print("[dim]0.[/dim] Return")

            choice = ask("\n[cyan]>[/cyan] ").strip()
            checkGlobalCommand(choice)

            try:
                choice = int(choice)
            except ValueError:
                printError("Invalid input!")
                pause()
                continue

            if choice == 0:
                return

            index = choice - 1
            if not (0 <= index < len(self.player.dungeonMaps)):
                printError("Invalid choice!")
                pause()
                continue

            dungeonMap = self.player.dungeonMaps.pop(index)  # spent the moment you step in - win, retreat, or die
            DungeonRun(self, dungeonMap).start()

    def playerMenu(self):
        while True:
            clearScreen()
            printHeader("Player Management")

            printSeparator()
            console.print("[dim]0.[/dim] [red]Exit[/red]")
            console.print("[dim]1.[/dim] [cyan]View Resources[/cyan]")
            console.print("[dim]2.[/dim] [green]View Runes[/green]")
            console.print("[dim]3.[/dim] [yellow]Equipment Management[/yellow]")
            console.print("[dim]4.[/dim] [magenta]View Abilities[/magenta]")

            choice = ask("[bold cyan]>[/bold cyan] ").strip()
            checkGlobalCommand(choice)

            try:
                choice = int(choice)
                match choice:
                    case 0:
                        return
                    case 1:
                        self.player.showInventory()
                        pause()
                    case 2:
                        self.player.showCraftingInventory()
                        pause()
                    case 3:
                        self.player.equipmentMenu()
                    case 4:
                        self.player.showAbilities()
                        pause()
                    case _:
                        printError("\nInvalid choice.\n")
            except ValueError as e:
                printError(f'[ERROR] {e}')

    def optionsMenu(self):
        while True:
            clearScreen()
            printHeader("Options Menu")

            printSeparator()
            console.print("[dim]0.[/dim] [red]Exit[/red]")
            console.print("[dim]1.[/dim] [gold1]Change Difficulty[/gold1]")
            console.print("[dim]2.[/dim] [green]Help Menu[/green]")
            console.print("[dim]3.[/dim] [orange1]Save Menu[/orange1]")
            console.print("[dim]4.[/dim] [gold1]Rename Yourself[/gold1]")
            debugStr = "Enable" if not self.debugAllowed else "Disable"
            console.print(f"[dim]5.[/dim] [dim cyan]{debugStr} Debugging[/dim cyan]")

            choice = ask("[bold cyan]>[/bold cyan] ").strip()
            checkGlobalCommand(choice)

            try:
                choice = int(choice)
                match choice:
                    case 0:
                        return
                    case 1:
                        self.changeDifficulty()
                    case 2:
                        self.help.helpMenu(self.player)
                    case 3:
                        self.saveMenu()
                    case 4:
                        name = ask("[bold cyan]Enter your new name:\n>[/bold cyan] ")
                        if name != '' and name != ' ':
                            self.player._name = name
                            printSuccess(f"Your new player name is now {self.player._name}")
                            pause()
                    case 5:
                        self.debugAllowed = not self.debugAllowed
                        debugStr = "enabled" if self.debugAllowed else "disabled"
                        printSuccess(f"Debug commands have been {debugStr}")
                    case _:
                        printError("\nInvalid choice.\n")
            except ValueError as e:
                printError(f'[ERROR] {e}')

    def saveMenu(self):
        while True:
            clearScreen()
            printHeader("Save Menu")

            if self.saveNum is not None:
                console.print(f"[info]Current save slot: {self.saveNum}[/info]")
            if self.hardcoreMode:
                console.print("[bold red]⚠️  HARDCORE MODE - Save will be deleted on death[/bold red]")

            printSeparator()
            console.print("[dim]0.[/dim] [red]Exit[/red]")
            console.print("[dim]1.[/dim] [green]Save Game[/green]")
            console.print("[dim]2.[/dim] [cyan]Load Game[/cyan]")
            console.print("[dim]3.[/dim] [orange1]Delete File[/orange1]")
            console.print("[dim]4.[/dim] [yellow]Undo Last Operation[/yellow]")
            choice = ask("\n[bold cyan]>[/bold cyan] ").strip()
            checkGlobalCommand(choice)
            try:
                choice = int(choice)
                match choice:
                    case 0:
                        return
                    case 1:
                        displayExistingSaves(self.accountId)
                        saveNum = ask("[cyan]Input the save number you want to save to: (0 to cancel)\n[bold]>[/bold][/cyan] ").strip()
                        checkGlobalCommand(saveNum)
                        if saveNum == '0':
                            printWarning("Cancelled Save")
                            return
                        else:
                            save(self, saveNum, self.accountId)
                            try:
                                self.saveNum = int(saveNum)
                            except ValueError:
                                pass
                        break
                    case 2:
                        displayExistingSaves(self.accountId)
                        saveNum = ask("[cyan]Input the save number you want to load from: (0 to cancel)\n[bold]>[/bold][/cyan] ").strip()
                        checkGlobalCommand(saveNum)
                        if saveNum == '0':
                            printWarning("Cancelled Load")
                            return
                        else:
                            data = load(saveNum, self.accountId)
                            if data:
                                self.player = deserialisePlayer(data['player'])
                                self.player._accountId = self.accountId
                                self.camp.deserialiseAll(data['camp'], self.player)
                                self.deserialise(data['game'])
                        try:
                            self.saveNum = int(saveNum) if not self.saveNum else self.saveNum
                        except ValueError:
                            pass
                        break
                    case 3:
                        displayExistingSaves(self.accountId)
                        saveNum = ask("[cyan]Input the save number you want to delete: (0 to cancel)\n[bold]>[/bold][/cyan] ").strip()
                        checkGlobalCommand(saveNum)
                        if saveNum == '0':
                            printWarning("Cancelled Save Deletion")
                            return
                        deleteSave(saveNum, self.accountId)
                    case 4:
                        undoLastOperation(self.accountId)
                    case _:
                        printError("Invalid choice.")
                        pause()
            except ValueError as e:
                printError(f"{e}")

    def postBattle(self, result: str, enemies: List[Enemy], *, waveEncounter: bool = False, lootBonus: int = 0):
        if result == "victory":
            self.player.onCombatEnd()
            self.player._mythicDispatch('onCombatEnd')
            if getattr(self, '_combatAffectsOverworldProgression', True):
                self.battlesWon += 1
                currentAreaLevel = self.areaLevel
                if self.player._level < AREA_LEVEL_SCALING_START_LEVEL:
                    levelBasedAreaLevel = 1 + self.player._level // AREA_LEVEL_LEVEL_STEP
                    self.areaLevel = max(self.areaLevel, levelBasedAreaLevel)
                elif self.areaLevel > 100:
                    self.areaLevel += 1 if self.battlesWon % 20 == 0 else 0
                else:
                    self.areaLevel += 1 if self.battlesWon % 10 == 0 else 0
                if currentAreaLevel != self.areaLevel: #if area level increased
                    clearScreen()
                    printHeader("Area Level Increased!")
                    console.print(f"[gold1]=== New Area Level: {self.areaLevel} ===[/gold1]")
                    console.print("[warning]Enemies will be stronger, and rewards will be greater...[/warning]")
            self.victory(enemies, waveEncounter, lootBonus)
        elif result == "defeat":
            if self.lootPool is not None and not self.hardcoreMode:
                raise DungeonDefeat() # dying in a dungeon only costs the haul. Hardcore characters still die for real
            clearScreen()
            displayDeath()
            console.print("[error]You have been defeated...[/error]")
            console.print("\n[bold]Final Stats:[/bold]")
            console.print(f"[cyan]Level:[/cyan] {self.player._level} | [xp]XP:[/xp] {self.player._xp} / {self.player._xpToNextLevel}")
            console.print(f"[success]Battles Won:[/success] {self.battlesWon}")
            console.print(f"[info]Difficulty:[/info] {self.difficulty.getDisplayName()}")

            if self.hardcoreMode:
                printHeader("HARDCORE MODE - SAVE DELETED", style="bold red")

                try:
                    savePath = _saveFilePath(self.saveNum, self.accountId)
                    if path.exists(savePath):
                        remove(savePath)
                        printInfo(f"Save {self.saveNum} has been permanently deleted.")
                except Exception as e:
                    printError(f"Failed to delete save: {e}")

            addToDeathLog(self)
            exit()

    def _singleCombat(self):
        console.print("[dim]You look around for a fight...[/dim]")
        time.sleep(1)
        console.print("[warning]You've encountered something![/warning]")
        time.sleep(1)
        enemies = self.generateEnemies()

        result = self.startCombat(enemies)
        self.postBattle(result, enemies)

    def _waveCombat(self):
        numWaves = random.randint(2, max(6, (3 + (self.player._level // 15))))
        currentWave = 1
        wavesCompleted = 0
        rewardPerWave = 100 // numWaves # final wave grants 100% increased item rarity/quantity
        lootBonus = 0
        fled = False

        while wavesCompleted < numWaves and not fled:
            console.print(f"[dim]Wave:[/dim] {currentWave}/{numWaves}")

            cont = ask("[bold red]Continue to the next wave? (Y/N)[/bold red]\n[cyan]>[/cyan] ").lower().strip()

            if cont == 'n':
                fled = True
                console.print("[dim]You fled from the rest of the waves![/dim]")

            elif cont == 'y':

                time.sleep(0.5)
                console.print("[dim]Next Wave Begins![/dim]")
                time.sleep(1)

                lootBonus += rewardPerWave

                enemies = self.generateEnemies(waveEncounter=True, lootBonus=lootBonus)

                result = self.startCombat(enemies)
                self.postBattle(result, enemies, waveEncounter=True, lootBonus=lootBonus)

                currentWave += 1
                wavesCompleted += 1

            else:
                continue

    def explore(self):
        if self.player._level < 20:
            self._singleCombat()
        else:
            while True:
                clearScreen()
                printHeader("Select Combat Style")
                console.print("[dim]0.[/dim] Exit")
                console.print("[dim]1.[/dim] Fight a random Enemy Encounter")
                console.print("[dim]2.[/dim] Fight waves of Enemies")

                try:
                    choice = int(ask("[cyan]>[/cyan] "))
                    if choice == 0:
                        return
                    elif choice == 1:
                        self._singleCombat()
                    elif choice == 2:
                        self._waveCombat()

                except ValueError:
                    printWarning("Invalid input")
                    continue
                return

    def generateEnemies(self, waveEncounter: bool = False, lootBonus: int = 0) -> List[Enemy]:
        numEnemies = random.randint(min(3, max(1, 1 + (self.player._level + self.areaLevel) // 40)), min(1 + (self.player._level + self.areaLevel) //25, 8))
        numEnemies = max(2, numEnemies) # every fight has at least 2 enemies

        enemies = []
        if waveEncounter:
            enemyLevel = self.player._level + (self.areaLevel // 2) - 1
        else:
            enemyLevel = self.player._level + self.areaLevel - 1
        difficulty = self.difficulty.getMultiplier()

        rarity = (self.player._stats['Bonuses']["item_rarity"] + self.player._getExtraBonuses('item_rarity') + lootBonus) / 100
        quantity = (self.player._stats['Bonuses']["item_quantity"] + self.player._getExtraBonuses('item_quantity') + lootBonus) / 100
        enemyRarity = self.player._stats['Bonuses']['enemy_rarity'] / 100 # already includes temporary and permanent modifiers

        encounterClasses = rollEncounterClasses(numEnemies)
        for enemyClass in encounterClasses:
            enemies.append(createEnemy(enemyLevel, difficulty, rarity, quantity, self.player.className, self.player._name,
                                        enemyClass=enemyClass, groupSize=numEnemies, playerLevel=self.player._level, enemyRarityBonus=enemyRarity))

        return enemies

    def _monitorCombatResults(self, enemies):
        """returns True if combat ended, False if still going"""
        result = self.combatManager.checkBattleEnd()
        if result:
            result = "victory" if result == "player" else "defeat"
            self.postBattle(result, enemies)
            return False
        return True

    def startCombat(self, enemies: List[Enemy], affectsOverworldProgression: bool = True):
        self._combatAffectsOverworldProgression = affectsOverworldProgression
        self.playerFledCombat = False
        clearScreen()
        printHeader("Combat Start")

        enemyTable = createEnemyPreview(enemies)
        console.print(enemyTable)

        pause()

        self.combatManager.startBattle(self.player, enemies)

        if getattr(self.player, 'pendingSkeleton', None):
            self.player.currentSkeleton = self.player.pendingSkeleton
            self.player.skeletonTurns = 3
            self.player.pendingSkeleton = None
            console.print(f"[dark_red]Necromancer: {self.player.currentSkeleton._name} joins you for the start of this battle![/dark_red]")
            pause()

        while self.combatManager.battleActive:
            if self._monitorCombatResults(enemies):
            
                currentUnit = self.combatManager.getCurrentUnit()
                if not currentUnit:
                    break

                if currentUnit.team == "player":
                    self.playerTurn(enemies)
                else:
                    self.enemyTurn(currentUnit)

            else:
                break

        return ""

    def playerTurn(self, enemies: List[Enemy]):
        self.player.onTurnStart(self.combatManager)
        self.player._mythicDispatch('onTurnStart', self.combatManager)
        if self.player.hasLiveConditionalModifiers():
            self.player._recalculateStats(False, True)

        if not self._monitorCombatResults(enemies):
            return

        usedBonusAction = False

        while True:
            clearScreen()
            printHeader(f"Your Turn: Round {self.combatManager.turnNumber}")
            intents = {e: self.combatManager.describeIntent(e) for e in enemies if not e._isDead}
            console.print(createTurnOrderStrip(self.combatManager.timeline.project(), self.player, enemies))
            console.print()
            createCombatStatusTable(self.player, enemies, intents)

            aliveEnemies = [e for e in enemies if not e._isDead]

            console.print("\n[bold cyan]=== Actions ===[/bold cyan]\n")
            if not usedBonusAction and self.player.consumable.useable:
                console.print(f"[dim]C.[/dim] [green]Use {self.player.consumable.name} to heal for {int(self.player.consumable.healPercent*100)}% Max HP.[/green] [bold](Bonus Action)[/bold]")
            if not usedBonusAction and self.player._foodInventory:
                console.print(f"[dim]E.[/dim] [green]Eat Food ({len(self.player._foodInventory)} available)[/green] [bold](Bonus Action)[/bold]")
            console.print("[dim]F.[/dim] [yellow]Flee from Combat[/yellow]")
            console.print("[dim]D.[/dim] [dim red]View Enemy Details[/dim red]")
            console.print("[dim]P. Pass Turn[/dim]")
            if self.player.className == 'Druid':
                console.print(f"[dim]Current Form:[/dim] {self.player.form.title()}")
            console.print()

            if self.player._abilities:
                abilities = self.player._abilities
                abilityTables = createAbilityTables(abilities, self.player._damageType)
                console.print(abilityTables)
                console.print()

            availableAbilities = list(abilities.items())
            action = ask("\n[cyan]Choose Action (number):[/cyan]\n> ").strip()

            if action.lower() == 'd':
                clearScreen()
                printHeader("Checking Enemy Data")
                for e in enemies:
                    console.print(e)
                    for slot, eq in e._equipment.items():
                        if eq is not None:
                            console.print(f"{slot}:\n{eq}")
                pause()
            elif action.lower() == 'c' and not usedBonusAction and self.player.consumable.useable:
                self.player.useConsumable()
                usedBonusAction = True
                continue
            elif action.lower() == 'e' and not usedBonusAction and self.player._foodInventory:
                clearScreen()
                printHeader("Eat Food")
                for i, food in enumerate(self.player._foodInventory, 1):
                    console.print(f"  [cyan]{i}.[/cyan] {food.describe()}")
                choice = ask("\n[cyan]Eat which food? (0 to cancel):\n> [/cyan]").strip()
                try:
                    index = int(choice) - 1
                except ValueError:
                    printError("Invalid input!")
                    pause()
                    continue
                if index == -1:
                    continue
                if not (0 <= index < len(self.player._foodInventory)):
                    printWarning("Invalid choice!")
                    pause()
                    continue
                food = self.player._foodInventory.pop(index)
                self.player.eatFood(food)
                usedBonusAction = True
                pause()
                continue
            elif action.lower() == 'f':
                console.print("[red]Fled from battle.[/red]")
                self.playerFledCombat = True
                self.combatManager.battleActive = False
                self.player.onCombatEnd()
                self.player._mythicDispatch('onCombatEnd')
                return
            elif action.lower() == 'p':
                console.print("[dim red1]You skipped your turn...[/dim red1]")
                time.sleep(0.5)
            else:
                try:
                    abilityIndex = int(action) - 1
                    if 0 <= abilityIndex < len(availableAbilities):
                        abilityName, ability = availableAbilities[abilityIndex]

                        success, message = ability.canUse(self.player)
                        if not success:
                            printWarning(message)
                            pause()
                            continue

                        if ability.targets in ["all", "multiple"]:
                            target = aliveEnemies[0]
                            console.print(f"\n[buff]{abilityName} will hit {'ALL enemies' if ability.targets == 'all' else 'MULTIPLE enemies'}[/buff]")
                        else:
                            if ability.category == 'damage':
                                target = self.chooseTarget(aliveEnemies)
                            else:
                                target = [self.player]

                        if target:
                            self.combatManager.performAttack(self.player, target, abilityName)
                            self.combatManager.resolveSkeletonAttack(self.player)
                            break
                    else:
                        printError(f"Invalid choice: {action}")
                except ValueError as e:
                    printError(f"{e}")
        pause()
        self.combatManager.nextTurn()

    def chooseTarget(self, enemies: List[Enemy]) -> Optional[Enemy]:
        for enemy in enemies:
            if enemy.taunting:
                return enemy

        if len(enemies) == 1:
            return enemies[0]

        while True:
            target = ask("[cyan]Choose target (number):[/cyan]\n> ").strip()
            try:
                index = int(target) - 1
                if 0 <= index < len(enemies):
                    return enemies[index]
                else:
                    printError(f"Invalid target: #{int(target) + 1}")
            except ValueError as e:
                printError(f"{e}")

    def enemyTurn(self, currentUnit):
        enemy = currentUnit.entity

        clearScreen()
        printHeader(f"{enemy.styledName}'s Turn")

        player = [self.player] if not self.player._isDead else []

        if player:
            self.combatManager.enemyTurn(enemy, player)

        pause()
        self.combatManager.nextTurn()

    def _stashDungeonLoot(self, pool, gold: int, resources: Dict[str, int], equipment: list, runes: list, dungeonMaps: list, campGoods: Dict[str, int]):
        pool.addGold(gold)
        for resource, amount in resources.items():
            pool.addResource(resource, amount)
        for name, amount in campGoods.items():
            pool.addCamp(name, amount)
        for piece in equipment:
            pool.addEquipment(piece)
        for category, runeType in runes:
            pool.addRune(category, runeType)
        for dungeonMap in dungeonMaps:
            pool.addMap(dungeonMap)

    def victory(self, enemies: List[Enemy], waveEncounter: bool = False, lootBonus: int = 0):
        clearScreen()
        displayVictory()

        totalXp = 0
        totalGold = 0
        allLoot = {}
        allEquipment = []
        allRunes = []
        allDungeonMaps = []

        blueprints = 0
        fuel = 0
        supplies = 0
        tradeVouchers = 0

        if self.camp.forge.level >= 1:
            fuel = random.randint(1, 3 + self.camp.forge.level)
            blueprints = random.randint(1, 2 + self.camp.forge.level)
        if self.camp.campfire.level >= 1:
            supplies = random.randint(1, 3 + self.camp.campfire.level)
        if self.camp.market.level >= 1:
            tradeVouchers = random.randint(0, 2 + (self.camp.market.level // 2))

        bus.emit(BattleWon(self.player))
        for enemy in enemies:
            totalXp += enemy.getExperienceReward()
            totalGold += enemy.getGoldReward()

            bus.emit(EnemyKilled(
                self.player,
                enemy.rarity.value if getattr(enemy, 'rarity', None) else 'common',
                enemy.className.value if getattr(enemy, 'className', None) else None
            ))

            resources, equipmentPool, runes = enemy.dropLoot()

            if enemy._lootTable.dungeonMap:
                allDungeonMaps.append(enemy._lootTable.dungeonMap)

            for resource, (minAmt, maxAmt, dropChance) in resources.items():
                minAmt = int(minAmt)
                maxAmt = int(maxAmt)
                if random.random() <= dropChance:
                    amount = random.randint(minAmt, maxAmt)
                    allLoot[resource] = allLoot.get(resource, 0) + amount

            for equipment, dropChance in equipmentPool:
                if random.random() <= dropChance:
                    allEquipment.append(equipment)

            for category, runeType in runes:
                allRunes.append((category, runeType))

        if waveEncounter:
            bonusRuneCap = (self.player._level // 20) + (self.areaLevel // 15)
            bonusRuneCount = random.randint(3, max(4, min(10, bonusRuneCap)))
            allRunes.extend(rollGuaranteedRunes(self.player._level, bonusRuneCount, marketSafe=True))

        pool = self.lootPool
        if pool is not None:
            totalXp = round(totalXp * pool.rewardMultiplier)

        xpBonus = self.player._stats['Bonuses']['xp_gain'] + lootBonus + (pool.effects.get('experience', 0) if pool is not None else 0)
        if xpBonus > 0:
            effectiveBonus = xpBonus / (1.5 + (xpBonus / 100))
            xpModifier = effectiveBonus / 100
        else:
            xpModifier = xpBonus / 100
        goldBonus = self.player._stats['Bonuses']['gold_gain'] + lootBonus

        if xpBonus > 0:
            bonusXp = round(totalXp * xpModifier)
            totalXp += bonusXp
            bus.emit(Narration(f"[buff]XP Bonus: +{bonusXp} (+{xpBonus}%)[/buff]"))
        if goldBonus > 0:
            bonusGold = round(totalGold * (goldBonus / 100))
            totalGold += bonusGold
            bus.emit(Narration(f"[buff]Gold Bonus: +{bonusGold} (+{goldBonus}%)[/buff]"))

        bus.emit(Narration("\n[gold1 bold]=== Rewards ===[/gold1 bold]"))
        self.player.gainExperience(totalXp)

        if pool is not None: # inside a dungeon nothing but experience is yours until the run ends
            self._stashDungeonLoot(pool, totalGold, allLoot, allEquipment, allRunes, allDungeonMaps,
                                   {'supplies': supplies, 'blueprints': blueprints, 'fuel': fuel, 'tradeVouchers': tradeVouchers})
            self.camp.campfire.applyHeal()
            return

        self.player.gainGold(totalGold)

        if supplies > 0:
            self.camp.campfire.supplies += supplies
            bus.emit(Narration(f"  [green]- Campfire Supplies: +{supplies}[/green]"))
        if blueprints > 0:
            self.camp.forge.blueprints += blueprints
            bus.emit(Narration(f"  [cyan]- Blueprints: +{blueprints}[/cyan]"))
        if fuel > 0:
            self.camp.forge.fuel += fuel
            bus.emit(Narration(f"  [yellow]- Forge Fuel: +{fuel}[/yellow]"))
        if tradeVouchers > 0:
            self.camp.market.tradeVouchers += tradeVouchers
            bus.emit(Narration(f"  [magenta]- Trade Vouchers: +{tradeVouchers}[/magenta]"))

        if allLoot:
            bus.emit(Narration("\n[cyan bold]=== Resources Accquired ===[/cyan bold]"))
            for item, quantity in allLoot.items():
                self.player.addItem(item, quantity)

        if allEquipment:
            bus.emit(Narration("\n[cyan bold]=== Equipment Found ===[/cyan bold]"))
            for equipment in allEquipment:
                console.print(equipment)

                isSigil = equipment.slot == 'sigil'

                if not isSigil and equipment.slot in self.player._equipment:
                    current = self.player._equipment[equipment.slot]
                    if current:
                        bus.emit(Narration(f"{equipment.compareTo(current)}"))

                if isSigil or equipment.slot in self.player._equipment:
                    bus.emit(Narration(f"[cyan]Equip {equipment.name}?[/cyan] | [green]Y to Equip[/green] | [red]N to place in Storage[/red] | [yellow]S to Quick Sell for[/yellow] {equipment.value} [yellow]Gold[/yellow] | [dim]Default = N[/dim]"))
                    choice = ask("[cyan]>[/cyan] ").strip().lower()
                    if choice == 'y':
                        slotKey = None
                        if isSigil:
                            unlockedSlots = SIGIL_SLOTS[:self.player.unlockedSigilSlots]
                            if len(unlockedSlots) > 1:
                                bus.emit(Narration("\n    [dim]Currently equipped sigils:[/dim]"))
                                for i, s in enumerate(unlockedSlots, 1):
                                    current = self.player._equipment.get(s)
                                    bus.emit(Narration(f"      {i}. {current.name if current else '[dim]empty[/dim]'}"))
                                slotChoice = ask(f"    [cyan]Which sigil slot? (1-{len(unlockedSlots)}):[/cyan] [dim](default = first empty)[/dim]\n> ").strip()
                                try:
                                    idx = int(slotChoice) - 1
                                    if 0 <= idx < len(unlockedSlots):
                                        slotKey = unlockedSlots[idx]
                                except ValueError:
                                    pass
                        if not self.player.equip(equipment, slot=slotKey):
                            self.player.addEquipmentToStorage(equipment)
                    elif choice == 's':
                        printInfo(f"Quick Sold {equipment.name} for {equipment.value} gold.")
                        self.player.gainGold(equipment.value)
                    else:
                        self.player.addEquipmentToStorage(equipment)
                else:
                    self.player.addEquipmentToStorage(equipment)

        if allRunes:
            bus.emit(Narration(f"\n[cyan bold]=== Runes ===[/cyan bold]"))
            for cat, rtype in allRunes:
                self.player.addRune(cat, rtype, 1)

        if allDungeonMaps:
            bus.emit(Narration(f"\n[cyan bold]=== Dungeon Maps ===[/cyan bold]"))
            for dungeonMap in allDungeonMaps:
                self.player.dungeonMaps.append(dungeonMap)
                bus.emit(Narration(f"  {dungeonMap.styledName} [dim](Level {dungeonMap.level})[/dim]"))

        self.camp.campfire.applyHeal()

def main():
    try:
        installDefaultPresenters()
        installMarketEffects()
        listenForFeedEvents()
        try:
            ensureServerRunning()
        except Exception:
            pass
        subprocess.Popen([ # create a korus watcher to silently track save file changes
            rootPath("tools", "korus_watch.exe"),
            rootPath("data", "saves"),
            "--log", rootPath("data", "watch", "save_watch.log"),
            "--interval", "10", "--silent"
        ])

        game = Game()
        game.titleScreen()
    except KeyboardInterrupt:
        printError("\n\nGame interrupted by user.")
        if game and game.player:
            response = ask("[cyan]Would you like to save before exiting? (y/n):[/cyan]\n> ").strip().lower()
            if response == "y":
                saveNum = ask("[cyan]Enter save slot number:[/cyan]\n> ").strip()
                save(game, saveNum, game.accountId)
    except Exception as e:
        console.print("\n" + "="*70)
        printError("CRITICAL ERROR - The game has crashed!")
        console.print("="*70)
        printError(f"\nError: {type(e).__name__}: {e}")
        saveConfirm = ask("\n[cyan]Save crash log data? (y/n):[/cyan]\n> ").strip().lower()

        if saveConfirm == 'y':
            logPath, jsonPath = logCrash(e, game)

            printInfo(f"\nCrash details saved to:")
            printInfo(f"  - {logPath}")
            printInfo(f"  - {jsonPath}")
            
        if game and hasattr(game, 'player') and game.player:
            saveCrash = ask("[green]Would you like to save your file before the game exits? (Y/N)[/green]\n[cyan]> [/cyan]").lower().strip()
            if saveCrash == 'y':
                printInfo("\nYour game state has been saved and can be recovered/loaded at any time. The crash save is save file 999")
                save(game, 999, game.accountId)
        pause()
        raise

if __name__ == "__main__":
    main()

...