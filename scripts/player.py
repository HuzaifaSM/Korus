from typing import Dict

from scripts.styles import console, pause, printWarning, clearScreen, printHeader
from .player_classes.classes import CLASSES, DESCRIPTIONS
from .player_classes.base import Player
from scripts.input.inputProvider import ask

def selectClass(quick: bool = False) -> Player:
    if quick:
        return CLASSES['Warrior']('The Hero')
    while True:
        clearScreen()
        printHeader("Class Select")
        for i, (classType, _) in enumerate(CLASSES.items(), 1):
            console.print(f"  [cyan]{i}:[/cyan] {classType}")
        console.print("\n[dim]Type a number to see class description, or select to play[/dim]")
        choice = ask("[cyan]What class do you want to play?[/cyan]\n> ").strip()
        try:
            choice = int(choice) - 1
            if 0 <= choice < len(CLASSES):
                chosen = list(CLASSES.keys())[choice]
                
                console.print(f"\n[bold gold1]{chosen}[/bold gold1]")
                console.print(f"{DESCRIPTIONS[chosen][chosen]}\n")

                confirm = ask("[cyan]Play as this class? (y/n):[/cyan] ").strip().lower()
                if confirm == 'y':
                    return CLASSES[chosen]('The Hero')
        except (ValueError, IndexError):
            printWarning("Invalid choice. Please try again.")

def deserialisePlayer(data: Dict) -> Player:
    className = data.get('className')
    playerName = data.get('name', 'The Hero')

    if not className or className not in CLASSES:
        printWarning(f"ERROR LOADING SAVE DATA: {className=}")
        pause()
        return
    else:
        player: Player = CLASSES[className](playerName)

    player.deserialise(data)

    return player

...