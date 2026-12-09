import time
from copy import deepcopy
from typing import Any, Dict
from ..entities import Entity, ELEMENTAL_RES, DIVINE_RES, OTHERWORLD_RES, ALL_RES, SIGIL_SLOTS
from ..styles import (
    console, pause,
    clearScreen, printHeader,
    printSeparator, printWarning, printSuccess, formatRarity,
    createEquipmentStoragePages, stepPage, selectFromNumberedList,
    checkGlobalCommand
)
from ..abilities import CLASS_ABILITIES
from ..items.items import ItemRarity
from ..items.blankCraftingSets import CRAFTING_SETS, rollCraftingTable, buildCuratedHand
from ..runeDrops import getRuneObject
from ..crafting.base import CraftOutcome
from ..difficulty import getActiveDifficulty
from ..stats import registryKey
from ..events.bus import bus
from ..events.worldEvents import LevelReached, BlankItemRevealed, RuneUsed
from ..events.progressionEvents import XpGained, MaxLevelReached, LevelUp, AbilityLearned
from scripts.input.inputProvider import ask

def _abilityChanged(old, new) -> bool:
    return (
        old.baseDamage != new.baseDamage or
        old.damageScaling != new.damageScaling or
        old.damageType != new.damageType or
        old.healBase != new.healBase or
        old.healPercent != new.healPercent or
        old.maxCooldown != new.maxCooldown or
        old.staminaCost != new.staminaCost or
        old.targets != new.targets or
        old.resources != new.resources or
        old.effects != new.effects or
        old.description != new.description
    )

KEEP = object() # in ASCENDANCY_COMBAT_VALUES: this ascendancy leaves the value alone when combat ends

class Player(Entity):
    # What a class's own state starts as, in one place instead of spread over __init__ and onCombatEnd. A value is a plain default, copied for every
    # player so a dict or list is never shared, or a function taking the player, for a default that depends on the player.
    INIT_VALUES: Dict[str, Any] = {}      # set once when the player is made
    COMBAT_VALUES: Dict[str, Any] = {}    # also set when the player is made, and set again whenever combat ends
    ASCENDANCY_COMBAT_VALUES: Dict[str, Dict[str, Any]] = {} # per ascendancy, replaces the COMBAT_VALUES entry, or is KEEP to skip it

    def __init__(self, name: str, health: int = 50, damage: int = 5, baseCritChance: float = 0.05, baseCritMulti: float = 1.5, damageType: str = "physical", speed: float = 1.0, /,
                 *, className: str = None, classDescription: str = "Basic Player", ascendancy = None, ascendancyDescription: str = None):
        super().__init__(health, damage, baseCritChance, baseCritMulti, damageType, speed, name, className)
        self.defaultDamageType = damageType
        self.classDescription = classDescription
        self._ascendancy: str = ascendancy
        self.ascendancyDescription: str = ascendancyDescription
        self.dungeonMaps: list = []
        self._maxLevel = 100
        self.isPlayer = True
        self._questBoard = None
        self._accountId: str = None
        self.gainClassAbilities()
        self._reInit()

    def serialise(self):
        temp = super().serialise()
        temp['maxLevel'] = self._maxLevel
        temp['dungeonMaps'] = [m.serialise() for m in self.dungeonMaps]
        return temp

    def deserialise(self, data):
        super().deserialise(data)
        self._maxLevel = data.get('maxLevel', 100)
        from ..dungeons.dungeonMap import DungeonMap
        self.dungeonMaps = [DungeonMap.deserialise(m) for m in data.get('dungeonMaps', [])]
        self.gainClassAbilities()

    def bypassesFormRequirement(self) -> bool:
        """Druid/Confluence: once fused, Form no longer gates which abilities can be used."""
        return False

    @property
    def unlockedSigilSlots(self) -> int:
        """Players start with 1 sigil slot, unlocking 1 more every 20 levels, up to 5 total."""
        return min(5, 1 + self._level // 20)

    def death(self):
        console.print("\n[bold red]" + "="*25 + "[/bold red]")
        console.print("[bold red]YOU HAVE DIED[/bold red]")
        console.print("[bold red]" + "="*25 + "[/bold red]\n")
        return True

    def _applyDefaults(self, table: Dict[str, Any], overrides: Dict[str, Any] = None):
        for name, value in table.items():
            if overrides and name in overrides:
                value = overrides[name]
            if value is KEEP:
                continue
            setattr(self, name, value(self) if callable(value) else deepcopy(value))
        for name, value in (overrides or {}).items(): # an ascendancy can add something the base table doesn't have
            if name not in table and value is not KEEP:
                setattr(self, name, value(self) if callable(value) else deepcopy(value))

    def _reInit(self):
        """puts all of the class's own state back to how a new player has it"""
        self._applyDefaults(self.INIT_VALUES)
        self._resetCombat()

    def _resetCombat(self):
        """puts everything that belongs to one combat back to its default"""
        self._applyDefaults(self.COMBAT_VALUES, self.ASCENDANCY_COMBAT_VALUES.get(self._ascendancy))

    def __rich__(self):
        return self.__str__()

    def __str__(self):
        return f"[health]HP:[/health] {self._health} / {self._maxHealth}\n[damage]Damage:[/damage] {self._damage} | Type: [{self._damageType}]{self._damageType.title()}[/{self._damageType}] | [speed]Speed:[/speed] {self._speed}\n[xp]XP:[/xp] {self._xp} / {self._xpToNextLevel}"

    def gainExperience(self, amount: int):
        self._xp += amount
        bus.emit(XpGained(self, amount, self._xp, self._xpToNextLevel))

        while self._xp >= self._xpToNextLevel:
            if self._level >= self._maxLevel:
                break
            self._levelUp() # already pauses once internally for its own content

    def _levelUp(self):
        if self._level < self._maxLevel:
            self._xp -= self._xpToNextLevel
            self._level += 1
            self.calcXpRequirement()

            self._baseHealth += 5
            self._baseDamage += 1
            self._baseSpeed += 0.01
            self._baseMaxStamina += 2
            self.consumable.updateValue(self._level)

            if self._level == self._maxLevel:
                bus.emit(MaxLevelReached(self))
            self._recalculateStats(False) # the LevelUp event covers the level-up screen - avoid _recalculateStats' own doPrint dump+pause too
            bus.emit(LevelUp(self))
            shownAbilityBanner = self.gainClassAbilities(True)
            self._health = self._maxHealth
            self._stamina = self._maxStamina
            bus.emit(LevelReached(self, self._level))
            if not shownAbilityBanner: # ability banners already pause on their own - avoid a redundant blank prompt
                pause()

    def gainClassAbilities(self, levelUp: bool = False) -> bool:
        """Returns True if at least one ability-learned/upgraded banner was shown (and paused on)."""
        if not self.className or self.className not in CLASS_ABILITIES:
            return False

        treesByName = CLASS_ABILITIES[self.className].get('base', {})
        ascendancyData = CLASS_ABILITIES[self.className].get(self._ascendancy, {})
        alterations = ascendancyData.get('alterations', {})
        ascendancyTrees = ascendancyData.get('abilities', {})

        shownAny = False

        def _learn(name, resolved):
            nonlocal shownAny
            if not resolved:
                return

            previous = self._abilities.get(name)
            isNew = previous is None
            isUpgrade = not isNew and _abilityChanged(previous, resolved)
            self._abilities[name] = resolved

            if levelUp and (isNew or isUpgrade): # won't print on deserialising or on init
                bus.emit(AbilityLearned(self, name, resolved, isNew))
                pause()
                shownAny = True

        for name, tree in treesByName.items():
            _learn(name, tree.getCurrentAbility(self._level, alterations.get(name)))

        for name, tree in ascendancyTrees.items():
            _learn(name, tree.getCurrentAbility(self._level, None))

        return shownAny

    def _forgetAscendancyAbilities(self):
        for ascendancyName, ascendancyData in CLASS_ABILITIES.get(self.className, {}).items():
            if ascendancyName == 'base':
                continue
            for abilityName in ascendancyData.get('abilities', {}):
                self.removeAbility(abilityName, doPrint=False)

    def onCombatEnd(self):
        """class overrides do whatever reads the combat's state first (end-of-combat heals and so on), then call super(), which resets it"""
        self._resetCombat()
        for a in self._abilities.values():
            a.cooldown = 0
        self._stamina = self._maxHealth
        self._stats['energy_shield'] = self.maxEnergyShield

        super().onCombatEnd()

    def _recalculateStats(self, doPrint: bool = True, inCombat: bool = False):
        super()._recalculateStats(doPrint, inCombat)
        weapon = self._equipment['weapon']
        if not weapon or not weapon.damageType:
            self._damageType = self.defaultDamageType

        difficulty = getActiveDifficulty()
        self._stats['Bonuses']['item_rarity'] += difficulty.getLootRarityBonus()
        self._stats['Bonuses']['item_quantity'] += difficulty.getLootQuantityBonus()
        self._stats['Bonuses']['enemy_rarity'] += difficulty.getEnemyRarityBonus()

    def _applyStatDelta(self, delta: dict, sign: int = 1, source: str = None):
        """Applies a table of stat changes. With a source, entries for Permanent stat block go onto ModifierStack under source instead.
        Every other entry changes an attribute directly."""
        for path, amount in delta.items():
            parts = path.split('.')
            if source and parts[:2] == ['_stats', 'Permanent']:
                stat = registryKey(parts[2])
                if sign > 0:
                    self.modifiers.set(source, stat, amount)
                else:
                    self.modifiers.remove(source, stat)
                continue
            target = self
            for p in parts[:-1]:
                target = target[p] if isinstance(target, dict) else getattr(target, p)
            leaf = parts[-1]
            if isinstance(target, dict):
                target[leaf] = target.get(leaf, 0) + amount * sign
            else:
                setattr(target, leaf, getattr(target, leaf) + amount * sign)

    def _applyAscendancy(self, ascendancy: str):
        self._applyStatDelta(self.ASCENDANCY_DELTAS[ascendancy], sign=1, source=f'ascendancy:{ascendancy}')

    def _removeOldAscendancy(self) -> bool:
        """takes current ascendancy's stat changes away. classes that do more override, call super() first, then return result"""
        if not hasattr(self, 'ASCENDANCY_DELTAS'):
            console.print(f"[warning]No ascendancy stat changes defined for {self.className}")
            return False
        delta = self.ASCENDANCY_DELTAS.get(self._ascendancy)
        if delta:
            self._applyStatDelta(delta, sign=-1, source=f'ascendancy:{self._ascendancy}')
        return True

    def updateAscendancy(self, ascendancy: str) -> bool:
        """always run super() before updating"""
        if self._ascendancy is not None:
            if self._removeOldAscendancy():
                self._forgetAscendancyAbilities()
                return True
            console.print("[warning]Unable to change ascendancy at this time[/warning]")
            pause()
            return False
        return True

    def equipmentMenu(self):
        while True:
            clearScreen()
            printHeader("Equipment Management")

            console.print("\n[bold cyan]=== Currently Equipped ===[/bold cyan]")
            hasEquipment = False
            for _, equip in self._equipment.items():
                if equip:
                    hasEquipment = True
                    console.print(equip)
            if not hasEquipment:
                console.print("  [dim]Nothing equipped[/dim]")

            # Show storage count
            console.print(f"\n[bold cyan]=== Equipment Storage ===[/bold cyan]")
            console.print(f"[dim]Items in storage: {len(self._equipmentStorage)}[/dim]")

            printSeparator()
            console.print("[dim]0.[/dim] [red]Return[/red]")
            console.print("[dim]1.[/dim] [green]Equip from Storage[/green]")
            console.print("[dim]2.[/dim] [yellow]Unequip to Storage[/yellow]")
            console.print("[dim]3.[/dim] [orange1]Compare Equipment[/orange1]")
            console.print("[dim]4.[/dim] [thistle1]Reveal Blank Items[/thistle1]")

            choice = ask("\n[bold cyan]>[/bold cyan] ").strip()
            checkGlobalCommand(choice)

            try:
                choice = int(choice)
                match choice:
                    case 0:
                        return
                    case 1:
                        self.equipFromStorage()
                    case 2:
                        self.unequipToStorage()
                    case 3:
                        self.compareEquipment()
                    case 4:
                        self.revealBlankItems()
                    case _:
                        printWarning("Invalid choice!")
                        time.sleep(1)
            except ValueError:
                printWarning("Invalid input!")
                time.sleep(1)

    def equipFromStorage(self):
        if not self._equipmentStorage:
            printWarning("No equipment in storage!")
            pause()
            return

        slots = []
        for slot in self._equipment.keys():
            if slot in SIGIL_SLOTS:
                if 'sigil' not in slots:
                    slots.append('sigil')
                continue
            slots.append(slot)

        while True:
            clearScreen()
            printHeader("Equip from Storage")

            console.print("\n[bold cyan]=== Choose a Slot ===[/bold cyan]")
            for i, slot in enumerate(slots, 1):
                count = sum(1 for equip in self._equipmentStorage if equip.slot == slot)
                countLabel = f"[dim]({count} in storage)[/dim]" if count else "[dim](none in storage)[/dim]"
                console.print(f"[cyan]{i}.[/cyan] {slot.capitalize()} {countLabel}")

            choice = ask("\n[cyan]Choose a slot to equip (0 to cancel):[/cyan]\n> ").strip()
            if choice == '0':
                return
            try:
                index = int(choice) - 1
            except ValueError:
                printWarning("Invalid input!")
                pause()
                continue
            if not (0 <= index < len(slots)):
                printWarning("Invalid choice!")
                pause()
                continue

            self._equipSlotFromStorage(slots[index])

    def _equipSlotFromStorage(self, slot: str):
        slotItems = [(i, equip) for i, equip in enumerate(self._equipmentStorage) if equip.slot == slot]
        if not slotItems:
            printWarning(f"No {slot.capitalize()} in storage!")
            pause()
            return

        inventoryPages = createEquipmentStoragePages([equip for _, equip in slotItems])
        totalPages = len(inventoryPages)
        currentPage = 1

        while True:
            clearScreen()
            printHeader(f"Equip {slot.capitalize()} from Storage")

            console.print(f"\n[bold cyan]=== {slot.capitalize()} (Page {currentPage}/{totalPages}) ===[/bold cyan]")
            console.print(inventoryPages[currentPage])

            prompt = "\n[cyan]Choose item to equip (0 to cancel"
            if totalPages > 1:
                prompt += ", N for next page, P for previous page"
            prompt += "):[/cyan]\n> "
            choice = ask(prompt).strip().lower()

            newPage = stepPage(currentPage, totalPages, choice)
            if newPage is not None:
                currentPage = newPage
                continue

            try:
                choiceIndex = int(choice) - 1
            except ValueError:
                printWarning("Invalid input!")
                pause()
                return
            break

        if not (0 <= choiceIndex < len(slotItems)):
            printWarning("Invalid choice!")
            pause()
            return

        storageIndex, equipment = slotItems[choiceIndex]

        if slot == 'sigil':
            unlockedSlots = SIGIL_SLOTS[:self.unlockedSigilSlots]
            targetSlot = next((s for s in unlockedSlots if self._equipment.get(s) is None), None)
            if targetSlot is None:
                console.print("\n[bold cyan]=== Choose Sigil Slot to Replace ===[/bold cyan]")
                for i, s in enumerate(unlockedSlots, 1):
                    equipped = self._equipment[s]
                    console.print(f"[cyan]{i}.[/cyan] {equipped.name}")
                replaceChoice = ask("\n[cyan]Choose a sigil slot (0 to cancel):[/cyan]\n> ").strip()
                if replaceChoice == '0':
                    return
                try:
                    replaceIndex = int(replaceChoice) - 1
                except ValueError:
                    printWarning("Invalid input!")
                    pause()
                    return
                if not (0 <= replaceIndex < len(unlockedSlots)):
                    printWarning("Invalid choice!")
                    pause()
                    return
                targetSlot = unlockedSlots[replaceIndex]
        else:
            targetSlot = slot

        # Show comparison if slot is occupied
        if self._equipment[targetSlot]:
            current = self._equipment[targetSlot]
            console.print(f"\n{equipment.compareTo(current)}")
            confirm = ask("\n[cyan]Equip this item? (y/n):[/cyan] ").strip().lower()
            if confirm != 'y':
                return

            # Unequip current and move to storage
            old = self.unequip(targetSlot)
            if old:
                self._equipmentStorage.append(old)

        # Equip new item and remove from storage
        if self.equip(equipment, slot=targetSlot):
            self._equipmentStorage.pop(storageIndex)
            printSuccess(f"Equipped {equipment.name}!")
            pause()

    def unequipToStorage(self):
        equippedSlots = [(slot, equip) for slot, equip in self._equipment.items() if equip]

        if not equippedSlots:
            printWarning("Nothing equipped!")
            pause()
            return

        clearScreen()
        printHeader("Unequip to Storage")

        console.print("\n[bold cyan]=== Equipped Items ===[/bold cyan]")

        def renderEquipped(i, slotEquip):
            slot, equip = slotEquip
            equipName = formatRarity(equip.name, equip.rarity.value)
            console.print(f"[cyan]{i}.[/cyan] [{slot.upper()}] {equipName}")
            console.print(f"{equip}")

        index = selectFromNumberedList(equippedSlots, "Choose item to unequip (0 to cancel):", render=renderEquipped)
        if index is None:
            return

        slot, equipment = equippedSlots[index]
        confirm = ask(f"\n[warning]Unequip {equipment.name}? (y/n):[/warning] ").strip().lower()
        if confirm == 'y':
            unequipped = self.unequip(slot)
            if unequipped:
                self._equipmentStorage.append(unequipped)
                printSuccess(f"Unequipped {equipment.name} to storage!")
                pause()

    def compareEquipment(self):
        clearScreen()
        printHeader("Compare Equipment")

        allEquipment = []
        for slot, equip in self._equipment.items():
            if equip:
                allEquipment.append((f"[EQUIPPED] {slot}", equip))
        for i, equip in enumerate(self._equipmentStorage):
            allEquipment.append((f"[STORAGE] #{i+1}", equip))

        if len(allEquipment) < 2:
            printWarning("Need at least 2 equipment pieces to compare!")
            return

        def renderChoice(i, locationEquip):
            location, equip = locationEquip
            equipName = formatRarity(equip.name, equip.rarity.value)
            console.print(f"  [cyan]{i}.[/cyan] [dim]{location}[/dim] {equipName}")

        console.print("\n[bold cyan]=== Select First Item ===[/bold cyan]")
        index1 = selectFromNumberedList(allEquipment, "Choose first item:", render=renderChoice)
        if index1 is None:
            return

        console.print("\n[bold cyan]=== Select Second Item ===[/bold cyan]")
        index2 = selectFromNumberedList(allEquipment, "Choose second item:", render=renderChoice, skip={index1})
        if index2 is None:
            return

        _, equip1 = allEquipment[index1]
        _, equip2 = allEquipment[index2]

        console.print("\n" + "="*50)
        console.print(equip1.compareTo(equip2))
        console.print("="*50)
        pause()

    def revealBlankItems(self):
        blankItems = [e for e in self._equipmentStorage if e.rarity == ItemRarity.BLANK]
        if not blankItems:
            printWarning("No Blank items in storage!")
            pause()
            return

        def renderChoice(i, item):
            status = " [dim](crafting in progress)[/dim]" if item.blankCuratedHand is not None else ""
            console.print(f"  [cyan]{i}.[/cyan] {item.name}{status}")

        clearScreen()
        printHeader("Reveal Blank Items")
        console.print("\n[bold cyan]=== Blank Items in Storage ===[/bold cyan]")
        index = selectFromNumberedList(blankItems, "Choose an item to reveal/continue crafting (0 to cancel):", render=renderChoice)
        if index is None:
            return

        self._craftBlankItem(blankItems[index])

    def _craftBlankItem(self, item):
        if item.blankCuratedHand is None:
            tableKey = rollCraftingTable()
            item.blankTableKey = tableKey
            item.blankCuratedHand = buildCuratedHand(tableKey, item)
            item._generateName()
            table = CRAFTING_SETS[tableKey]
            clearScreen()
            console.print(f"\n[bold thistle1]The item reveals itself as a {table['displayName']} item![/bold thistle1]")
            console.print(f"[dim]{table['description']}[/dim]")
            bus.emit(BlankItemRevealed(self))
            pause()

        tableKey = getattr(item, 'blankTableKey', None)
        table = CRAFTING_SETS.get(tableKey, {'displayName': 'Unknown'})

        while True:
            clearScreen()
            printHeader(f"Blank Crafting - {table['displayName']} Hand")
            console.print(item)
            printSeparator()

            hand = item.blankCuratedHand
            console.print("[cyan bold]Your Hand:[/cyan bold]")
            for i, entry in enumerate(hand, 1):
                rune = getRuneObject(entry['category'], entry['runeType'])
                if not rune:
                    continue
                console.print(f"  [cyan]{i}.[/cyan] {rune.name} [dim]x{entry['count']}[/dim] - {rune.description}")

            console.print("\n[cyan]Options:[/cyan]")
            console.print("  [dim]#.[/dim] Apply a rune from your hand")
            console.print("  [dim]S.[/dim] Finish Safely (locks the item, no risk)")
            console.print("  [dim]G.[/dim] Finish with a Gamble (apply the Destabilisation Rune)")
            console.print("  [dim]0.[/dim] Leave crafting (your hand is saved, come back anytime)")

            choice = ask("\n[cyan]>[/cyan] ").strip()
            checkGlobalCommand(choice)

            if choice == '0':
                return

            if choice.lower() == 's':
                confirm = ask("\n[cyan]Lock the item in safely? This ends crafting with no risk. (y/n):\n>[/cyan] ").strip().lower()
                if confirm == 'y':
                    item.maxEntropy = 0
                    item._generateName()
                    clearScreen()
                    printSuccess("=== ITEM LOCKED IN ===")
                    console.print(item)
                    pause()
                    return
                continue

            if choice.lower() == 'g':
                destabEntries = [e for e in hand if e['category'] == 'destabilisation']
                if not destabEntries:
                    printWarning("No Destabilisation Rune in this hand!")
                    pause()
                    continue
                confirm = ask("\n[dark_red bold]Destabilise the item now? This rolls the real outcome table - there's a real chance of a brick. (y/n):[/dark_red bold]\n> ").strip().lower()
                if confirm != 'y':
                    continue
                entry = destabEntries[0]
                rune = getRuneObject(entry['category'], entry['runeType'])
                result = rune.apply(item, self)
                bus.emit(RuneUsed(self, entry['category'], entry['runeType']))
                item.update()
                item._generateName()
                self._recalculateStats(False)
                clearScreen()
                console.print(f"[bold]{result.message}[/bold]")
                console.print(item)
                pause()
                return

            try:
                index = int(choice) - 1
            except ValueError:
                printWarning("Invalid input!")
                pause()
                continue
            if not (0 <= index < len(hand)):
                printWarning("Invalid choice!")
                pause()
                continue

            entry = hand[index]
            rune = getRuneObject(entry['category'], entry['runeType'])
            if not rune:
                printWarning("That rune could not be found!")
                pause()
                continue

            console.print(f"\n[yellow]Applying:[/yellow] {rune.name}")
            console.print(f"[dim]{rune.description}[/dim]")
            confirmApply = ask("\n[cyan]Confirm? (y/n):\n>[/cyan] ").strip().lower()
            if confirmApply != 'y':
                continue

            result = rune.apply(item, self)
            item.update()
            item._generateName()
            self._recalculateStats(False)

            console.print(f"\n[bold]{result.message}[/bold]")
            if result.outcome in (CraftOutcome.SUCCESS, CraftOutcome.PARTIAL_SUCCESS):
                entry['count'] -= 1
                if entry['count'] <= 0:
                    hand.remove(entry)
                bus.emit(RuneUsed(self, entry['category'], entry['runeType']))
            pause()

