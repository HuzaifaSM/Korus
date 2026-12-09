from .base import Player
from ..mathUtils import roundHalfUp
from ..modifiers import Lifetime
from ..styles import selectFromNumberedList, console, clearScreen, printHeader
from ..hit import Hit, RESISTANCE_GROUPS
import random
import math

HUSK_DESCRIPTIONS = {
    "Husk": "[class_husk]An amalgamation of flesh and skin, unable to fall within a single hit.[/class_husk]\n"
        "- Your health bar is split into 4 Health Sections. Each Health Section has an equal percentage of health within it.\n"
        "- You cannot lose more than a single Health Section in one turn. Normal healing cannot heal into a different Health Section.\n"
        "- Whenever you drop down a Health Section, gain 3 Temper per missing Health Section.\n"
        "- Temper: +2 Damage, +1 Damage Reduction. Temper gains +3% Effect per Level.\n"
        "- Abilities that spend Temper deal 20% Increased Damage and grant 1% Lifesteal per 2 Temper used. Healing from Temper can bring you into a different Health Section.\n"
        "[bold]Starting Stats[/bold] 60 Health | 5 Damage | 7.5% Crit Chance | 150% Crit Damage | Physical Damage | 0.9 Speed",
    #ascendancies
    "Carapace": "[lore]Flesh yields. Shell does not. Harden beyond their limits, until nothing leaves a dent, and leave your spines in all that dare attack you.[/lore]"
        "- +1 Total Health Section. Temper no longer grants Damage Reduction. Temper has +100% Increased Effect.\n"
        "- Enemies take 0.5% Max Health Physical Damage upon hitting you per Temper you have, to a maximum of 5% Max Health Damage.\n"
        "- Attacks gain 1% of Max Health as Added Physical Damage. Convert 20% of Physical Damage into a random Elemental Damage Type on each hit.\n"
        "- Temper grants Shield equal to the amount of health healed, and grants 1 Plated.\n"
        "- Plated: Max 5 stacks, +10% Increased Elemental Damage, 2% Less Damage Taken, attacks apply 1 Barb to targets hit per Plated.\n"
        "- Barb: Upon attacking, enemies take 1% Max Health Physical Damage per Barb, and lose 50% of their Barbs.\n"
        "[bold]Stat Changes:[/bold] +25 HP. +2 Damage. -0.1 Speed. +15% Physical Resistance.",
    "Ironhide": "[lore]Flesh and iron, blending into one, forever shifting. Swallow their blows, then their armour. What remains was never meant to bend.[/lore]"
        "- If your Armour Rating is equal to or more than double your Max Health, become Steeled: gain 10% of Max Health as Added Armour and -1 Health Section.\n"
        "- If your Max Health is greater than your Armour Rating, become Engorged: gain 20% of your Armour Rating as Max Health and +1 Health Section.\n"
        "- If you are not Steeled or Engorged, become Melded: At the start of your turn, gain 1% of Max Health as Added Armour, heal for 2% of your Armour Rating, and take 5% Less Damage.\n"
        "- Temper no longer grants Damage Reduction, and instead grants 3% Increased Armour per stack. Whenever you drop down a Health Section, gain 2 Temper per missing Health Section.\n"
        "- Non-critical hits gain 2% of your Armour Rating as added Physical Damage. Critical Hits heal 1% Max HP per Temper you have.\n"
        "- Upon killing an enemy:\n"
        "   - If you are Steeled, all remaining enemies take Physical damage equal to 5% of your Armour Rating, and you gain 3% Less Armour Rating per enemy hit for the rest of combat.\n"
        "   - If you are Engorged, your attack is treated as a Critical Hit, and you steal 10% of the victim's Armour Rating for the rest of combat.\n"
        "   - If you are Melded, all remaining overkill damage is dealt to all remaining enemies as non-lethal Physical Damage, and you heal for 3% of the victim's Max Health.\n"
        "[bold]Stat Changes:[/bold] +25 HP. -5 Damage. -0.1 Speed. 5% Increased Maximum Life. +50 Armour. 10% Less Evasion.",
    "Chrysalis": "[lore]Hold. Shift. Transform. Growth is not gentle, and neither are you. Nothing they do fazes you. Adapt, then move to the next.[/lore]" 
        "- Temper has a maximum of 20 stacks. At the start of your turn, gain 1 Temper per full Health Section you have, and gain buffs for the rest of the turn depending on which Health Section you currently are in:\n"
        "   - 1st Health Section (76-100% Health): Take 15% Less Damage from all attacks, regenerate 5% of your Max Health, and you gain Thorns equal to 2% of your highest Defensive stat for this turn.\n"
        "   - 2nd Health Section (51-75% Health): Gain 5% Lifesteal for this turn. Attacks have +2% Lifesteal per Temper consumed. The first hit you take deals 10% Less Damage.\n"
        "   - 3rd Health Section (26-50% Health): Gain added Physical Damage equal to 10% of your Base Damage +1% per Temper. Gain 3% Increased Physical Damage per Temper.\n"
        "   - 4th Health Section (1-25% Health): Gain +5% Crit Chance, 50% Increased Crit Multi. Upon dealing a Critical Hit, gain +6% Crit Multi per Temper.\n"
        "- Whenever an enemy dies in combat, heal for 5% of their Max Health and regenerate 20% of your missing Stamina, the healing can bring you into a different Health Section.\n"
        "[bold]Stat Changes:[/bold] -25 Health. +8 Damage. +0.15 Speed. +5 Stamina Regeneration. +25% Crit Multi.",
    "Molt": "[lore]Cast it off. All of it. Every price you pay is another victory they'll never comprehend.[/lore]"
        "- +4 Total Health Sections. You can lose up to 3 Health Sections per turn. You can heal past 1 Health Section in a single turn.\n"
        "- For every missing Health Section, gain 8% Increased Damage, +0.5% Crit Chance, and +5% Crit Multi.\n"
        "- For every filled Health Section, gain 6% Increased Damage Reduction, 1% Max Health as Thorns, and 1% of Current Health as Added Physical Damage.\n"
        "- Gain 1 Skin when losing a Health Section from enemy attacks, and 2 Skin when being critically hit.\n"
        "- Skin: Max 12 Stacks. Per Skin: 4% Increased Damage Dealt, 2% Increased Damage Taken. At the start of your turn, you may choose to spend Skin for one of the following buffs:\n"
        "   - Spend all Skin (Decay): Per Skin spent: Your next attack deals 10% Increased Physical damage, has +1% Lifesteal and +0.5% Execution Threshold. You cannot gain Skin for 2 turns.\n"
        "   - Spend 6 Skin (Rend): Your next attack is a guaranteed critical hit with +25% Crit Multi and 20% Increased Crit Multi.\n"
        "   - Spend 3 Skin (Regrow): Heal 1 Health Section.\n"
    #"   - Spend 2 Skin (Harden): Gain Shield Equal to 8% Max Health, and reflect 20% of damage prevented by your Shield.\n"
        "- Temper has a maximum of 15 Stacks. You now only gain 1 Temper per missing Health Section when dropping down Health Sections. Temper also grants +0.4% Max Health Regeneration per stack.\n"
        "[bold]Stat Changes:[/bold] -30 HP. +6 Damage. +0.1 Speed. +5% Crit Chance, +30% Crit Multi.",
    "Exuviae": "[lore]Leave the corpse behind. Emerge from it whole. Watch them batter at dead skin, and gorge on them before they see their mistake.[/lore]"
        "- The first time you drop into your lowest Health Section in combat, at the start of your next turn, immediately heal to 50% Max HP, and deal Physical Damage equal to 20% of your Max Health to all enemies.\n"
        "- -1 Total Health Section. You gain unique effects at the start of each turn based on the Health Section you start in:\n"
        "   - 1st Health Section (67-100% Health): 30% of damage dealt by enemies is instead split to all remaining enemies. If there are no other enemies alive, you gain +30% Increased Damage.\n"
        "   - 2nd Health Section (34-66% Health): Store the first hit taken each turn. At the start of your next turn, heal for 30% of the damage taken, and gain 30% of the damage taken as Added Physical Damage.\n"
        "   - 3rd Health Section (1-33% Health): Killing an enemy heals you for 13% of their Max Health, this healing can bring you into a different Health Section. Gain 1 Temper per 3% Max Health healed from any source.\n"
        "- Temper now also grants 1% Max Health Regeneration. Temper has 50% Increased Effect. Temper has a maximum of 10 Stacks.\n"
        "[bold]Stat Changes:[/bold] -20 Health. +8 Damage. -0.05 Speed.",
}

SKIN_OPTIONS = [ # name, cost, description
    ("Decay", None, "Spends all your Skin. Your next attack this turn deals 10% Increased Physical Damage, has +1% Lifesteal and +0.5% Execution Threshold per skin Spent. Prevents Skin gain for 2 turns."),
    ("Rend", 6, "Your next attack this turn is a guaranteed critical hit with +25% Crit Multi and 20% Increased Crit Multi."),
    ("Regrow", 3, "Heal 1 Health Section (10% Max Health)."),
    #("Harden", 2, "Gain Shield Equal to 8% Max Health. Until your next turn, reflect 20% of damage prevented by your Shield."),
]

class Husk(Player):
    INIT_VALUES = {
        'maxTemper': 0,
        'temperEffect': 1.0,
        'temperGainOnSectionLoss': 3,
        'totalHealthSections': 4, # real used value
        'defaultHealthSections': 4, # background value which takes non-ascendancy effects into account (e.g. +1 max health sections from gear)
        'maxSectionsLostPerTurn': 1,
        'maxPlated': 5,
        'maxSkin': 12,
    }
    COMBAT_VALUES = {
        'temper': 0,
        'temperLifesteal': 0,
        'sectionsLostThisTurn': 0,
        'sectionsHealedThisTurn': 0,
        'sectionAtTurnStart': lambda p: p.calculateHealthSections()[0],
        'plated': 0, 'steeled': False, 'engorged': False, 'melded': False,
        'chrysalisState': 0, 'chrysalis2ndStateHitTaken': False,
        'skin': 0, 'moltDecayTurns': 0, 'moltShieldReflect': False,
        'exuviaeHeal': False, 'exuviaeHealUsed': False, 'exuviaeTurnSection': 0, 'exuviaeAbsorbedDamage': 0, 'exuviaeBonusDamage': 0,
    }

    def __init__(self, name, health=60, damage=5, damageType='physical', speed=0.9):
        super().__init__(name, health, damage, 0.075, 1.5, damageType, speed, className='Husk', classDescription=HUSK_DESCRIPTIONS['Husk'])

    def _levelUp(self):
        super()._levelUp()
        self.temperEffect += 0.03

    def calculateHealthSections(self) -> tuple[int, int, int]:
        """returns (currentSection, fullSections, missingSections)\n
        currentSection: 1 = highest"""
        filled = math.ceil(self._health * self.totalHealthSections / self._maxHealth) # sections with any hp
        currentSection = self.totalHealthSections - filled + 1 # 1 = top
        fullSections = self._health * self.totalHealthSections // self._maxHealth
        missing = self.totalHealthSections - filled

        return currentSection, fullSections, missing

    def sectionBounds(self, section: int | None = None) -> tuple[int, int]:
        """(lowest, highest) hp inside the current section. 1 = top"""
        sections, maxHealth = self.totalHealthSections, self._maxHealth
        if section is None:
            section = self.calculateHealthSections()[0]
        filled = sections - section + 1
        return (filled - 1) * maxHealth // sections + 1, filled * maxHealth // sections

    def realTemperValue(self, temperVal: int) -> float:
        return temperVal * self.temperEffect

    def gainTemper(self, amount: int):
        if self.maxTemper != 0:
            self.temper = min(self.maxTemper, self.temper + amount)
        else:
            self.temper += amount

    def loseTemper(self, amount: int):
        self.temper = max(0, self.temper - amount)

    def gainPlated(self):
        if self._ascendancy != 'Carapace':
            return
        if self.plated >= 5:
            return
        self.plated += 1
        self.modifiers.add('Carapace Plated', 'increased_elemental_damage', 10, lifetime=Lifetime.COMBAT)
        self.modifiers.add('Carapace Plated', 'less_damage_taken', 2, lifetime=Lifetime.COMBAT)

    @property
    def skin(self) -> int:
        return self._skinStacks

    @skin.setter
    def skin(self, value: int):
        """Skin's modifiers follow the number, so Skin can be spent by anything, including an ability's resource cost"""
        self._skinStacks = max(0, min(self.maxSkin, int(value)))
        if self._skinStacks:
            self.modifiers.set('Molt Skin stacks', 'increased_damage', 4 * self._skinStacks, lifetime=Lifetime.COMBAT)
            self.modifiers.set('Molt Skin stacks', 'increased_damage_taken', 2 * self._skinStacks, lifetime=Lifetime.COMBAT)
        else:
            self.modifiers.remove('Molt Skin stacks', 'increased_damage')
            self.modifiers.remove('Molt Skin stacks', 'increased_damage_taken')

    def gainSkin(self):
        if self._ascendancy != 'Molt':
            return
        if self.skin >= self.maxSkin:
            return
        if self.moltDecayTurns:
            return

        self.skin += 1

    def loseSkin(self, amount: int):
        if self._ascendancy != 'Molt':
            return
        self.skin -= amount

    def spendSkin(self):
        if self._ascendancy != 'Molt':
            return
        if self.skin <= 0:
            return

        clearScreen()
        printHeader('Spend Skin')

        options = [s for s in SKIN_OPTIONS if s[1] is None or s[1] is not None and self.skin >= s[1]]
        if not options:
            return

        console.print(f"You have {self.skin} Skin available.\n")
        def render(i, option):
            name, cost, text = option
            costText = f"{self.skin}" if cost is None else str(cost)
            console.print(f"[cyan]{i}.[/cyan] {name} [dim](Cost: {costText} Skin)[/dim] - {text}")
        index = selectFromNumberedList(options, "Spend Skin? (0 to skip)", render)
        if index is None:
            return

        name, cost, _ = options[index]
        if cost is None:
            cost = self.skin
        if name == 'Decay':
            self.modifiers.set('Molt Decay Buff', 'increased_physical_damage', 10 * self.skin, lifetime=Lifetime.TURN)
            self.modifiers.set('Molt Decay Buff', 'lifesteal', self.skin, lifetime=Lifetime.TURN)
            self.modifiers.set('Molt Decay Buff', 'execute_threshold', self.skin / 2, lifetime=Lifetime.TURN)
            self.moltDecayTurns = 2
        elif name == 'Rend':
            self.modifiers.set('Molt Rend Buff', 'crit_chance', 1, lifetime=Lifetime.TURN)
            self.modifiers.set('Molt Rend Buff', 'crit_multi', 0.25, lifetime=Lifetime.TURN)
            self.modifiers.set('Molt Rend Buff', 'increased_crit_multi', 20, lifetime=Lifetime.TURN)
        elif name == 'Regrow':
            heal = self._maxHealth / self.totalHealthSections
            self.heal(heal, reason='Molt Regrow', ignoreCeiling=True)
        # elif name == 'Harden':
        #     shield = roundHalfUp(self._maxHealth * 0.08)
        #     self._shield += shield
        #     self.moltShieldReflect = True

        self.loseSkin(cost)

    def gainSteeled(self):
        if self._ascendancy != 'Ironhide':
            return
        self.loseEngorged()
        self.loseMelded()
        gain = roundHalfUp(self._maxHealth * 0.1)
        self.modifiers.set('Steeled', 'added_armour', gain, lifetime=Lifetime.COMBAT)
        self.steeled = True

    def loseSteeled(self):
        if self._ascendancy != 'Ironhide':
            return
        self.modifiers.remove('Steeled', 'added_armour')
        self.steeled = False

    def gainEngorged(self):
        if self._ascendancy != 'Ironhide':
            return
        self.loseSteeled()
        self.loseMelded()
        healthGain = roundHalfUp(self.armour * 0.2)
        self.modifiers.set('Engorged', 'added_health', healthGain, lifetime=Lifetime.COMBAT)
        self.engorged = True

    def loseEngorged(self):
        if self._ascendancy != 'Ironhide':
            return
        self.modifiers.remove('Engorged', 'added_health')
        self.engorged = False

    def gainMelded(self):
        if self._ascendancy != 'Ironhide':
            return
        self.loseSteeled()
        self.loseEngorged()
        armourGain = roundHalfUp(self._maxHealth * 0.01)
        self.modifiers.set('Melded', 'added_armour', armourGain, lifetime=Lifetime.COMBAT)
        self.melded = True

    def loseMelded(self):
        if self._ascendancy != 'Ironhide':
            return
        self.modifiers.remove('Melded', 'added_armour')
        self.melded = False

    def heal(self, amount, doPrint = True, reason = None, *, ignoreCeiling = False):
        before = self.calculateHealthSections()[0]
        healed = super().heal(amount, doPrint, reason, ignoreCeiling=ignoreCeiling)
        if self._ascendancy == 'Molt' and not ignoreCeiling: # heals that ignore the ceiling (Regrow) don't use up the free section
            after = self.calculateHealthSections()[0]
            if after < before:
                self.sectionsHealedThisTurn += before - after
        elif self._ascendancy == 'Carapace':
            if reason and 'temper' in reason.lower():
                self._shield += healed
                self.gainPlated()
        return healed

    def _healCeiling(self):
        if not self.combatUnit:
            return self._maxHealth
        if self._ascendancy == 'Molt' and self.sectionsHealedThisTurn < 1: # Molt may heal up through one Health Section per turn
            return self.sectionBounds(max(1, self.calculateHealthSections()[0] - 1))[1]
        return self.sectionBounds()[1]

    def _healthFloor(self):
        deepest = self.sectionAtTurnStart + self.maxSectionsLostPerTurn
        return 0 if deepest > self.totalHealthSections else self.sectionBounds(deepest)[0]

    def serialise(self):
        temp = super().serialise()
        temp['maxTemper'] = self.maxTemper
        temp['temperEffect'] = self.temperEffect
        temp['totalHealthSections'] = self.totalHealthSections
        temp['defaultHealthSections'] = self.defaultHealthSections
        temp['temperGainOnSectionLoss'] = self.temperGainOnSectionLoss
        temp['maxSectionsLostPerTurn'] = self.maxSectionsLostPerTurn
        return temp

    def deserialise(self, data):
        super().deserialise(data)
        self.maxTemper = data['maxTemper']
        self.temperEffect = data['temperEffect']
        self.totalHealthSections = data['totalHealthSections']
        self.defaultHealthSections = data['defaultHealthSections']
        self.temperGainOnSectionLoss = data['temperGainOnSectionLoss']
        self.maxSectionsLostPerTurn = data['maxSectionsLostPerTurn']

    def _recalculateStats(self, doPrint = True, inCombat = False):
        if self._ascendancy == 'Ironhide':
            self.totalHealthSections = self.defaultHealthSections - self.steeled + self.engorged

        if inCombat:
            if self._ascendancy not in ['Carapace', 'Ironhide']:
                self.modifiers.set('Temper', 'damage_reduction', self.realTemperValue(self.temper), lifetime=Lifetime.COMBAT)

            if self._ascendancy == 'Ironhide':
                self.modifiers.set('Temper', 'increased_armour', self.realTemperValue(3 * self.temper), lifetime=Lifetime.COMBAT)
                armour = self.armour
                health = self._maxHealth
                if armour >= health * 2:
                    target = 'steeled'
                elif health > armour:
                    target = 'engorged'
                else:
                    target = 'melded'
                if not getattr(self, target): # a state only changes when another one takes over
                    {'steeled': self.gainSteeled, 'engorged': self.gainEngorged, 'melded': self.gainMelded}[target]()
                    self.totalHealthSections = self.defaultHealthSections - self.steeled + self.engorged

            elif self._ascendancy == 'Exuviae':
                self.modifiers.set('Exuviae Temper', 'hp_regen', 0.01 * self._maxHealth * self.realTemperValue(self.temper), lifetime=Lifetime.COMBAT)

        super()._recalculateStats(doPrint, inCombat)

    def onHeal(self, healAmount):
        if self._ascendancy == 'Exuviae':
            if self.exuviaeTurnSection == 3:
                healPercent = int((healAmount / self._maxHealth) * 100)
                self.gainTemper(healPercent // 3)

    def _afterSectionsLost(self, before, after):
        for missing in range(before[2] + 1, after[2] + 1): # one pass per lost section
            self.sectionsLostThisTurn += 1
            self.gainTemper(self.temperGainOnSectionLoss * missing)

            if self._ascendancy == 'Molt':
                self.gainSkin()

    def spendHealthForAbility(self, amount):
        """a health cost can neither kill a Husk nor take it through more Health Sections than it may lose in a turn"""
        before = self.calculateHealthSections()
        floor = max(1, self._healthFloor())
        self._health = max(self._health - amount, min(floor, self._health))
        self._afterSectionsLost(before, self.calculateHealthSections())

    def damage(self, damage, damageType = 'physical', combatUnit=None, *, lethal = True, attacker = None, parts = None):
        before = self.calculateHealthSections()
        healthBefore = self._health
        result = super().damage(damage, damageType, combatUnit, lethal=lethal, attacker=attacker, parts=parts)
        
        if self._isDead:
            return result

        after = self.calculateHealthSections()
        self._afterSectionsLost(before, after)

        if self._ascendancy == 'Exuviae':
            if after[0] == self.totalHealthSections and not self.exuviaeHeal: # lowest health section
                self.exuviaeHeal = True

            if self.exuviaeTurnSection == 2 and not self.exuviaeAbsorbedDamage:
                self.exuviaeAbsorbedDamage = max(0, healthBefore - self._health) # only the first hit each turn, and only what was actually lost

        return result

    def onBeforeHit(self, hit, attacker, combatManager):
        enemies = combatManager.allAlive

        if self._ascendancy == 'Ironhide':
            if self.melded:
                hit.moreTaken(0.95, f"{self._name}'s Melded") # worded 'take 5% Less Damage'

        elif self._ascendancy == 'Chrysalis':
            if self.chrysalisState == 2 and not self.chrysalis2ndStateHitTaken:
                hit.moreTaken(0.9, f"{self._name}'s Chrysalis Second Health Section") # worded 'The first hit you take deals 10% Less Damage'
                self.chrysalis2ndStateHitTaken = True

        elif self._ascendancy == 'Exuviae':
            if self.exuviaeTurnSection == 1:
                if len(enemies) > 1:
                    reflectedHit = Hit.single(hit.damage).scale(0.3)
                    hit.damage -= reflectedHit.damage
                    for e in enemies:
                        e.takeHit(Hit.single(reflectedHit.damage / len(enemies), 'physical', attacker=self, target=e))

        return

    def onCriticallyHit(self, attacker, combatManager, critDamage, damageType):
        critDamage = super().onCriticallyHit(attacker, combatManager, critDamage, damageType)
        if self._ascendancy == 'Molt':
            self.gainSkin()
            self.gainSkin()

        return critDamage

    def onDamaged(self, hit, attacker, damageReductionValue, combatManager):
        if attacker is None:
            return

        if self._ascendancy == 'Carapace':
            damage = roundHalfUp(attacker._maxHealth * min(0.05, 0.005 * self.temper))
            attacker.takeHit(Hit.single(damage, 'physical', attacker=self, target=attacker, tags={'thorns'}))

        elif self._ascendancy == 'Molt':
            if self.moltShieldReflect:
                reflect = roundHalfUp(hit.shieldPrevented * 0.2)
                attacker.takeHit(Hit.single(reflect, hit.damageType, attacker=self, target=attacker, tags={'thorns'}))

    def onCrit(self, targets, combatManager, critDamage):
        if self._ascendancy == 'Ironhide':
            heal = roundHalfUp(self.temper * 0.01 * self._maxHealth)
            self.heal(heal, reason='Ironhide critical heal')

        return critDamage

    def onAbilityCast(self, ability, combatManager):
        """the effects abilities have on the Husk itself, read once per use"""
        fx = ability.effects.get('self', {})

        temperFx = fx.get('gain_temper')
        if temperFx:
            _, full, missing = self.calculateHealthSections()
            self.gainTemper(temperFx.get('amount', 0) + temperFx.get('per_missing_section', 0) * missing + temperFx.get('per_full_section', 0) * full)

        if self._ascendancy == 'Carapace':
            for _ in range(fx.get('gain_plated', {}).get('stacks', 0)):
                self.gainPlated()
            barbs = fx.get('apply_barbs_all', {}).get('amount', 0)
            if barbs:
                for enemy in combatManager.allAlive:
                    enemy.applyBarbs(barbs)

        elif self._ascendancy == 'Ironhide':
            rider = fx.get('ironhide_rider')
            if rider:
                if self.steeled:
                    self._shield += roundHalfUp(self._maxHealth * rider.get('steeled_shield', 0))
                elif self.engorged:
                    self.heal(self._maxHealth * rider.get('engorged_heal', 0), reason=ability.name)
                elif self.melded:
                    self.gainTemper(rider.get('melded_temper', 0))

        elif self._ascendancy == 'Molt':
            for _ in range(fx.get('gain_skin', {}).get('stacks', 0)):
                self.gainSkin()

        self._recalculateStats(False, True)

    def onAttack(self, hit, target, combatManager, ability, crit = False):
        super().onAttack(hit, target, combatManager, ability, crit)
        self.temperLifesteal = 0

        armourDamage = ability.effects.get('self', {}).get('armour_as_damage', {}).get('percent', 0)
        if armourDamage:
            hit.add('physical', self.armour * armourDamage / 100)

        hit.damage += self.realTemperValue(2 * self.temper)

        if 'temper' in ability.resources.get('required', {}):
            hit.increase(0.2, "Spent Temper")
            temperSpent = ability.resources.get('required', {}).get('temper', 0)

            self.temperLifesteal = temperSpent // 2
            if self._ascendancy == 'Chrysalis':
                if self.chrysalisState == 2:
                    self.temperLifesteal += 2 * temperSpent

            self._recalculateStats(False, True)

        if self._ascendancy == 'Carapace':
            hit.add('physical', self._maxHealth * 0.01) # attacks gain 1% of Max Health as Added Physical Damage
            hit.convert('physical', random.choice(RESISTANCE_GROUPS['elemental']), 0.2) # and 20% of Physical Damage becomes a random Elemental type
            target.entity.applyBarbs(self.plated)

        elif self._ascendancy == 'Ironhide':
            if not crit:
                hit.add('physical', self.armour * 0.02)

        elif self._ascendancy == 'Chrysalis':
            if self.chrysalisState == 3:
                addedPercentage = 0.1 + (0.01 * self.temper)
                gainedDamage = self._baseDamage * addedPercentage
                hit.add('physical', gainedDamage)

        elif self._ascendancy == 'Molt':
            _, filled, _ = self.calculateHealthSections()
            hit.add('physical', 0.01 * self._health * filled)

        elif self._ascendancy == 'Exuviae':
            hit.add('physical', self.exuviaeBonusDamage)
            self.exuviaeBonusDamage = 0

        return

    def onAfterAttack(self, hit, target, targetUnit, combatManager):
        healPerHit = hit.ability.effects.get('self', {}).get('heal_per_target_hit', {}).get('percent', 0) if hit.ability else 0
        if healPerHit:
            self.heal(self._maxHealth * healPerHit, reason=hit.ability.name, ignoreCeiling=True)

        if self.temperLifesteal:
            self.heal(hit.total * self.temperLifesteal / 100, reason='Temper', ignoreCeiling=True)

    def onKill(self, entity = None, attackData = None, combatManager=None):
        super().onKill(entity, attackData, combatManager)

        ability = attackData.get('ability') if attackData else None
        killHeal = ability.effects.get('onKill', {}).get('heal', {}).get('percent', 0) if ability else 0
        if killHeal:
            self.heal(self._maxHealth * killHeal, reason=ability.name)

        if self._ascendancy == 'Ironhide':
            if self.steeled:
                enemies = combatManager.allAlive
                enemiesHit = len(enemies)
                for e in enemies:
                    e.takeHit(Hit.single(0.05 * self.armour, 'physical', attacker=self, target=e))
                self.modifiers.add('Ironhide Steeled kill', 'increased_armour', -3 * enemiesHit, lifetime=Lifetime.COMBAT)
            elif self.engorged:
                self.onCrit(entity, combatManager, self.critMulti)
                self.modifiers.add('Ironhide Gorged kill', 'added_armour', 0.1 * entity.armour, lifetime=Lifetime.COMBAT)
            elif self.melded:
                heal = entity._maxHealth * 0.03
                self.heal(heal, reason='Ironhide Melded kill')
                overkillDamage = abs(entity._health)
                for e in combatManager.allAlive:
                    e.takeHit(Hit.single(overkillDamage, 'physical', attacker=self, target=e), lethal=False)

        elif self._ascendancy == 'Chrysalis':
            heal = entity._maxHealth * 0.05
            staminaHeal = roundHalfUp((self._maxStamina - self._stamina) * 0.2)
            self.heal(heal, reason='Chrysalis kill', ignoreCeiling=True)
            self._stamina = min(self._maxStamina, self._stamina + staminaHeal)

        elif self._ascendancy == 'Exuviae':
            if self.exuviaeTurnSection == 3:
                heal = 0.13 * entity._maxHealth
                self.heal(heal, reason='Exuviae Third Section kill', ignoreCeiling=True)

        return {}

    def onTurnStart(self, combatManager):
        self.sectionAtTurnStart = self.calculateHealthSections()[0]
        self.sectionsLostThisTurn = 0
        self.sectionsHealedThisTurn = 0
        
        super().onTurnStart(combatManager)

        if self._ascendancy == 'Chrysalis':
            current, full, _ = self.calculateHealthSections()
            self.gainTemper(full)
            self.chrysalisState = current
            if self.chrysalisState == 1:
                self.modifiers.set('Chrysalis First Health Section', 'less_damage_taken', 15, lifetime=Lifetime.TURN)
                heal = 0.05 * self._maxHealth
                self.heal(heal, reason='Chrysalis First Health Section', ignoreCeiling=True)
                highestDef = self.highestDefensiveStat[1]
                self.modifiers.set('Chrysalis First Health Section', 'thorns', highestDef, lifetime=Lifetime.TURN)
            elif self.chrysalisState == 2:
                self.modifiers.set('Chrysalis Second Health Section', 'lifesteal', 5, lifetime=Lifetime.TURN)
                self.chrysalis2ndStateHitTaken = False
            elif self.chrysalisState == 3:
                self.modifiers.set('Chrysalis Third Health Section', 'increased_physical_damage', self.realTemperValue(3 * self.temper), lifetime=Lifetime.TURN)
            elif self.chrysalisState == 4:
                self.modifiers.set('Chrysalis Fourth Health Section', 'crit_chance', 0.05, lifetime=Lifetime.TURN)
                self.modifiers.set('Chrysalis Fourth Health Section', 'increased_crit_multi', 50, lifetime=Lifetime.TURN)
                self.modifiers.set('Chrysalis Fourth Health Section', 'crit_multi', 0.06 * self.temper, lifetime=Lifetime.TURN)

        elif self._ascendancy == 'Ironhide':
            if self.melded:
                heal = roundHalfUp(self.armour * 0.02)
                self.heal(heal, reason='Melded armour heal', ignoreCeiling=True)

        elif self._ascendancy == 'Molt':
            if self.moltDecayTurns > 0:
                self.moltDecayTurns -= 1
            self.moltShieldReflect = False
            self.spendSkin()

            heal = roundHalfUp(0.004 * self._maxHealth * self.temper)
            self.heal(heal, reason='Molt Temper Regeneration', ignoreCeiling=True)

            current, full, missing = self.calculateHealthSections()
            self.modifiers.set('Molt missing Health Sections', 'increased_damage', 8 * missing, lifetime=Lifetime.TURN)
            self.modifiers.set('Molt missing Health Sections', 'crit_chance', 0.005 * missing, lifetime=Lifetime.TURN)
            self.modifiers.set('Molt missing Health Sections', 'crit_multi', 0.05 * missing, lifetime=Lifetime.TURN)

            self.modifiers.set('Molt filled Health Sections', 'increased_damage_reduction', 6 * full, lifetime=Lifetime.TURN)
            self.modifiers.set('Molt filled Health Sections', 'thorns', roundHalfUp(0.01 * self._maxHealth * full), lifetime=Lifetime.TURN)

        elif self._ascendancy == 'Exuviae':
            if self.exuviaeHeal and not self.exuviaeHealUsed:
                self._health = self._maxHealth // 2
                self.exuviaeHealUsed = True
                aoeDamage = roundHalfUp(self._maxHealth * 0.2)
                for e in combatManager.allAlive:
                    e.takeHit(Hit.single(aoeDamage, 'physical'))

            if self.exuviaeAbsorbedDamage > 0: # heals once, the damage bonus is kept for the next attack
                self.exuviaeBonusDamage = self.exuviaeAbsorbedDamage * 0.3
                self.heal(roundHalfUp(self.exuviaeBonusDamage), reason='Exuviae Second Section Absorbed Hit')
                self.exuviaeAbsorbedDamage = 0

            self.exuviaeTurnSection = self.calculateHealthSections()[0]

            if self.exuviaeTurnSection == 1:
                if len(combatManager.allAlive) == 1:
                    self.modifiers.set('Exuviae First Section Buff', 'increased_damage', 30, lifetime=Lifetime.TURN)

            elif self.exuviaeTurnSection == 2:
                pass # handled elsewhere

            elif self.exuviaeTurnSection == 3:
                pass # handled elsewhere

        self._recalculateStats(False, True)

    ASCENDANCY_DELTAS = {
        'Carapace': {
            '_baseHealth': 25,
            '_baseDamage': 2,
            '_baseSpeed': -0.1,
            '_stats.Permanent.physical': 15,
            'totalHealthSections': 1,
            'defaultHealthSections': 1,
            'temperEffect': 1.0,
        },
        'Ironhide': {
            '_baseHealth': 25,
            '_baseDamage': -5,
            '_baseSpeed': -0.1,
            '_stats.Permanent.increased_health': 5,
            '_stats.Permanent.added_armour': 50,
            '_stats.Permanent.increased_evasion': -10,
            'temperGainOnSectionLoss': -1,
        },
        'Chrysalis': {
            '_baseHealth': -25,
            '_baseDamage': 8,
            '_baseSpeed': 0.15,
            '_stats.Permanent.stamina_regen': 5,
            '_stats.Permanent.crit_multi': 0.25,
            'maxTemper': 20,
        },
        'Molt': {
            '_baseHealth': -30,
            '_baseDamage': 6,
            '_baseSpeed': 0.1,
            '_stats.Permanent.crit_chance': 0.05,
            '_stats.Permanent.crit_multi': 0.3,
            'totalHealthSections': 4,
            'defaultHealthSections': 4,
            'maxSectionsLostPerTurn': 2,
            'maxTemper': 15,
            'temperGainOnSectionLoss': -2,
        },
        'Exuviae': {
            '_baseHealth': -20,
            '_baseDamage': 8,
            '_baseSpeed': -0.05,
            'totalHealthSections': -1,
            'defaultHealthSections': -1,
            'temperEffect': 0.5,
            'maxTemper': 10,
        }
    }

    def updateAscendancy(self, ascendancy):
        if not super().updateAscendancy(ascendancy):
            return
        self._ascendancy = ascendancy
        self.ascendancyDescription = HUSK_DESCRIPTIONS[ascendancy]
        self._applyAscendancy(ascendancy)
        self._recalculateStats()
        self.gainClassAbilities(True)
        return True

