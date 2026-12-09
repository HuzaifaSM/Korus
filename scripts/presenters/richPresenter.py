from ..events.bus import EventBus
from ..events.events import Narration, DamageTaken, ShieldAbsorbed, Healed
from ..events.progressionEvents import XpGained, MaxLevelReached, LevelUp, AbilityLearned
from ..styles import console, formatDamageValue, formatDamageParts, formatAbilityCost, formatEffectsDetailed, displayLevelUp

class RichRepresenter:
    def __init__(self, bus: EventBus):
        bus.subscribe(Narration, self.onNarration)
        bus.subscribe(DamageTaken, self.onDamageTaken)
        bus.subscribe(ShieldAbsorbed, self.onShieldAbsorbed)
        bus.subscribe(Healed, self.onHealed)
        bus.subscribe(XpGained, self.onXpGained)
        bus.subscribe(MaxLevelReached, self.onMaxLevelReached)
        bus.subscribe(LevelUp, self.onLevelUp)
        bus.subscribe(AbilityLearned, self.onAbilityLearned)


    def onNarration(self, e: Narration):
        console.print(e.text)

    def onDamageTaken(self, e: DamageTaken):
        damageTypeFormatted = f'[{e.damageType}]{e.damageType.title()}[/{e.damageType}]'
        dmgColour = formatDamageValue(e.amount)
        if e.parts: # a mixed hit: say how much of the total each damage type was
            console.print(f"[damage]- {e.target._name} took[/damage] [{dmgColour}]{e.amount}[/{dmgColour}] [damage]damage[/damage] [dim]({formatDamageParts(e.parts)})[/dim]{f'[dim] | {e.shieldPrevented} damage prevented with shield[/dim]' if e.shieldPrevented != 0 else ''} | [health]HP remaining: {e.healthRemaining} / {e.maxHealth}[/health]")
            return
        console.print(f"[damage]- {e.target._name} took[/damage] [{dmgColour}]{e.amount}[/{dmgColour}] [damage]{damageTypeFormatted} damage.[/damage]{f'[dim] | {e.shieldPrevented} damage prevented with shield[/dim]' if e.shieldPrevented != 0 else ''} | [health]HP remaining: {e.healthRemaining} / {e.maxHealth}[/health]")

    def onShieldAbsorbed(self, e: ShieldAbsorbed):
        console.print(f"[cyan]- {e.target._name}'s shield fully absorbed the hit![/cyan] [dim]{e.shieldPrevented} damage prevented with shield[/dim] | [health]HP remaining: {e.healthRemaining} / {e.maxHealth}[/health]")

    def onHealed(self, e: Healed):
        if e.quiet:
            return
        reasonStr = f" due to {e.reason}" if e.reason else ""
        console.print(f"[success]{e.target._name} healed for {e.amount} HP{reasonStr}.[/success] | [dim]HP Remaining: {e.healthRemaining} / {e.maxHealth}[/dim]")

    def onXpGained(self, e: XpGained):
        console.print(f"[xp]Gained {e.amount} XP.[/xp] [dim]Total XP: {e.total} / {e.required}[/dim]")

    def onMaxLevelReached(self, e: MaxLevelReached):
        console.print("[gold1]Congratulations! You have reached the maximum level![/gold1]")

    def onLevelUp(self, e: LevelUp):
        displayLevelUp(e.player)

    def onAbilityLearned(self, e: AbilityLearned):
        ability = e.ability
        title = "CLASS ABILITY LEARNED" if e.isNew else "ABILITY UPGRADED"
        emoji = "🌟" if e.isNew else "⬆️"
        spacer = " " if e.isNew else "  " # the up-arrow emoji renders double-width in most terminals, swallowing a single trailing space
        colour = "gold1" if e.isNew else "cyan"
        console.print(f"\n[bold]{'='*50}[/bold]")
        console.print(f"[{colour}]{emoji}{spacer}{title}: {e.name} {emoji}[/{colour}]")
        console.print(f"[bold]{'='*50}[/bold]")
        if ability.damageType:
            damageTypeFormatted = f"[{ability.damageType}]{ability.damageType.title()}[/{ability.damageType}]"
            console.print(f"[cyan]Base Damage:[/cyan] {ability.baseDamage} [dim]+ {ability.damageScaling*100:.0f}% of your damage[/dim] ({damageTypeFormatted})")
        if ability.healBase or ability.healPercent:
            console.print(f"[heal]Heal:[/heal] {ability.healBase} [dim]+ {ability.healPercent*100:.0f}% of your Max HP[/dim]")
        console.print(f"[cyan]Cooldown:[/cyan] {ability.maxCooldown} turns")
        costStr = formatAbilityCost(ability.resources, ability.staminaCost)
        if costStr != "-":
            console.print(f"[cyan]Cost:[/cyan] {costStr}")
        for line in formatEffectsDetailed(ability.effects):
            console.print(f"[buff]- {line}[/buff]")
        console.print(f"[bold]{'='*50}[/bold]\n")
