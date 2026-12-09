from dataclasses import dataclass
from typing import Callable, Dict, FrozenSet, Iterator, Optional, Tuple

DAMAGE_TYPES = ('physical', 'fire', 'cold', 'lightning', 'dark', 'holy', 'arcane', 'earth', 'psychic', 'ethereal', 'chaos')
RESISTANCE_GROUPS = {
    'elemental': ('fire', 'earth', 'cold', 'lightning'),
    'divine': ('holy', 'dark', 'arcane'),
    'otherworld': ('chaos', 'ethereal', 'psychic'),
    'all': DAMAGE_TYPES,
}
ALL_DAMAGES = ('physical', 'fire', 'cold', 'lightning', 'dark', 'holy', 'arcane', 'earth', 'psychic', 'ethereal', 'chaos', 'elemental', 'divine', 'otherworld')

RESISTANCE_BASE_CAP = 75
RESISTANCE_HARD_CAP = 90

@dataclass(frozen=True)
class StatDef:
    key: str
    percent: bool = False
    default: float = 0
    cap: Optional[float] = None
    divisor: float = 1
    spreadsTo: Tuple[str, ...] = ()
    onItem: bool = False # changes item itself but doesn't affect wearer
    bonus: bool = False # kept in entity's 'Bonuses' block, summed from equipment each recalculation
    wired: bool = True # False = no implementation of affix
    label: Optional[str] = None
    phrase: Optional[str] = None # how an affix on this stat reads on an item, e.g. '{value}% of Physical Damage Gained as Extra Fire'
    onAffixAdded: Optional[Callable] = None # (item, affix) : for stats that have to change the item the moment they're added

    @property
    def name(self) -> str:
        return self.label or self.key.replace('_', ' ').title()

class StatRegistry:
    def __init__(self):
        self._stats: Dict[str, StatDef] = {}

    def register(self, statDef: StatDef):
        assert statDef.key not in self._stats, f"{statDef.key!r} is already registered"
        self._stats[statDef.key] = statDef

    def add(self, *keys: str, **meta):
        for key in keys:
            self.register(StatDef(key, **meta))

    def get(self, key: str) -> StatDef:
        try:
            return self._stats[key]
        except KeyError:
            raise KeyError(f"{key!r} is not a registered stat - check for typo") from None

    def __contains__(self, key: str) -> bool:
        return key in self._stats

    def __iter__(self) -> Iterator[StatDef]:
        return iter(self._stats.values())

    def __len__(self) -> int:
        return len(self._stats)

    def bonusDefaults(self) -> Dict[str, float]:
        return {s.key: s.default for s in self if s.bonus}

    @property
    def percentKeys(self) -> FrozenSet[str]:
        return frozenset(s.key for s in self if s.percent)

    def name(self, key: str) -> str:
        return self.get(key).name

    def expand(self, key: str) -> Tuple[str, ...]:
        """the real stats a shorthand stands for, or just stat itself"""
        return self.get(key).spreadsTo or (key,)

    def clamp(self, key: str, value: float) -> float:
        cap = self.get(key).cap
        return value if cap is None else min(value, cap)

    def formatValue(self, key: str, value: float) -> str:
        sign = "+" if value > 0 else ""
        return f"{sign}{value}{'%' if self.get(key).percent else ''}"

    def affixAdded(self, item, affix):
        """lets a stat react to being rolled onto an item. stats nobody has registered are ignored on purpose"""
        statDef = self._stats.get(affix.stat)
        if statDef and statDef.onAffixAdded:
            statDef.onAffixAdded(item, affix)

def _addDurability(item, affix):
    if affix.isFlat:
        item.durability += affix.value
    else:
        item.durability = int(item.durability * (1 + (affix.value / 100)))

STATS = StatRegistry()

STATS.add('health', 'damage', 'speed', 'added_stamina', 'armour', 'evasion', 'energy_shield')
STATS.add('durability', onItem=True, onAffixAdded=_addDurability)
STATS.add('entropy', 'entropy_resistance', onItem=True)
STATS.add('armour_evasion', spreadsTo=('armour', 'evasion'), onItem=True, label='Armour and Evasion')
STATS.add('armour_energy_shield', spreadsTo=('armour', 'energy_shield'), onItem=True, label='Armour and Energy Shield')
STATS.add('evasion_energy_shield', spreadsTo=('evasion', 'energy_shield'), onItem=True, label='Evasion and Energy Shield')

for _damageType in DAMAGE_TYPES:
    STATS.add(f'{_damageType}_resistance', f'max_{_damageType}_resistance', percent=True)
for _group, _members in RESISTANCE_GROUPS.items():
    STATS.add(f'{_group}_resistance', percent=True, spreadsTo=tuple(f'{t}_resistance' for t in _members))
    STATS.add(f'max_{_group}_resistance', percent=True, spreadsTo=tuple(f'max_{t}_resistance' for t in _members))

# damage mixing: what an attack's damage is turned into. Read by items/damageMixing.py when a hit is built.
# gains add damage of another type, conversions move it. Kept apart from the Bonuses block on purpose: there are well over a hundred of them
GAIN_TARGETS = ('physical', 'fire', 'cold', 'lightning', 'earth', 'dark', 'holy', 'arcane') # never psychic, chaos, ethereal or true
GAIN_SOURCES = DAMAGE_TYPES + tuple(RESISTANCE_GROUPS) # a single type, a group of types, or 'all'
CONVERSION_SOURCES = tuple(group for group in RESISTANCE_GROUPS if group != 'all') # converting out of a whole group, into a type outside it
MIXING_STATS: Dict[str, Tuple[str, str, str]] = {} # stat key -> ('gain' or 'convert', source, target)

def damageGroupMembers(source: str) -> Tuple[str, ...]:
    """the damage types a mixing source stands for"""
    return RESISTANCE_GROUPS.get(source, (source,))

for _source in GAIN_SOURCES:
    for _target in GAIN_TARGETS:
        if _source != _target:
            _key = f'gain_{_source}_as_{_target}'
            MIXING_STATS[_key] = ('gain', _source, _target)
for _source in CONVERSION_SOURCES:
    for _target in DAMAGE_TYPES:
        if _target not in RESISTANCE_GROUPS[_source]:
            _key = f'convert_{_source}_to_{_target}'
            MIXING_STATS[_key] = ('convert', _source, _target)
for _key, (_kind, _source, _target) in MIXING_STATS.items():
    STATS.add(_key, percent=True, phrase='{value}% of ' + _source.title() + ' Damage ' + ('Gained as Extra ' if _kind == 'gain' else 'Converted to ') + _target.title())

# flat damage of one type, rolled on weapons. Read by Equipment.recalculateDamage, which folds it into the weapon's damage
# and remembers each type's share of it, so attacks can be dealt as a mix (see items/damageMixing.py)
ADDED_DAMAGE_STATS: Dict[str, str] = {f'added_{_damageType}_damage': _damageType for _damageType in DAMAGE_TYPES} # stat key -> damage type
STATS.add(*ADDED_DAMAGE_STATS)

# percentage increased damage of one type. Applied to that type's share of an attack once its mix is built (see items/damageMixing.py),
# so damage gained as extra or converted into a type is increased by it too
INCREASED_DAMAGE_STATS: Dict[str, str] = {f'increased_{_damageType}_damage': _damageType for _damageType in ALL_DAMAGES} # stat key -> damage type
STATS.add(*INCREASED_DAMAGE_STATS, percent=True, bonus=True)

STATS.add('crit_chance', 'crit_multi', percent=True, divisor=100, bonus=True)
STATS.add('stun_avoidance', 'crit_resistance', percent=True, cap=100, bonus=True)
STATS.add('resistance_penetration', percent=True, cap=200, bonus=True)
STATS.add('chance_to_block', percent=True, cap=75, bonus=True)
STATS.add('enemy_rarity', cap=100, bonus=True)
STATS.add('healing_magnitude', default=100, bonus=True)

STATS.add(
    'ailment_avoidance', 'crit_chance_when_faster', 'lifesteal', 'damage_reduction', 'increased_damage_reduction', 'increased_defenses',
    'chance_to_bleed', 'chance_to_multihit', 'chance_to_apply_vulnerable', 'chance_to_apply_exposed', 'chance_to_stun',
    'buff_effect_increased_low_hp', 'mana_cost_reduced', 'mana_damage_return_increased',
    'insanity_swing_increased', 'insanity_penalty_reduction', 'insanity_extreme_effect_increased',
    'lost_damage_increased', 'favour_defensive_effect_increased', 'favour_heal_increased', 'unleash_cost_reduced',
    'vengeance_consume_crit_damage_increased', 'ghostly_heal_increased', 'echo_damage_increased',
    percent=True, bonus=True,
)

STATS.add(
    'added_armour', 'added_evasion', 'added_energy_shield', 'increased_armour', 'increased_evasion', 'increased_energy_shield',
        'increased_crit_chance', 'increased_crit_multi',
)

STATS.add(
    'item_rarity', 'item_quantity', 'xp_gain', 'gold_gain', 'added_multihits', 'hp_regen', 'stamina_regen',
    'added_damage', 'increased_damage', 'increased_health', 'added_health', 'health_on_hit', 'health_on_kill',
    'stamina_on_hit', 'stamina_on_kill', 'thorns', 'execute_threshold',
    'increased_damage_taken', 'ability_cost_multiplier',
    'rage_gain_on_attack', 'rage_gain_on_hit', 'max_rage', 'mastery_gain_flat', 'beast_form_damage_flat',
    'verdance_gain_flat', 'human_form_defenses_flat', 'aggression_gain_flat', 'discipline_gain_flat',
    'trained_threshold_reduction', 'dedicated_threshold_reduction', 'allin_threshold_reduction',
    'hope_gain_flat', 'hopeless_gain_flat', 'blood_spike_gain_flat', 'favour_gain_flat',
    'static_flow_gain_flat', 'vengeance_gain_flat', 'siphon_cap_flat', 'siphon_immune',
    bonus=True,
)

# rolled by market affixes and handled in items/marketEffects.py. the phrase is how each reads on an item
_MARKET_PHRASES = {
    'armour_increase_low_hp': '{value}% Increased Armour while below 50% Health',
    'evasion_increase_low_hp': '{value}% Increased Evasion while below 50% Health',
    'energy_shield_increase_low_hp': '{value}% Increased Energy Shield while below 50% Health',
    'speed_increase_low_hp': 'Gain {value}% of your Base Speed while below 50% Health',
    'resistance_increase_low_hp': '+{value}% to All Resistances while below 50% Health',
    'healing_magnitude_low_hp': '{value}% Increased Healing Magnitude while below 50% Health',
    'crit_multi_full_hp': '+{value}% Critical Multiplier while at Full Health',
    'resistance_per_status_effect': '+{value}% to All Resistances per Negative Status Effect on you',
    'damage_reduction_per_status_effect': '{value}% Less Damage Taken per Negative Status Effect on you',
    'evasion_increase_until_hit': '{value}% Increased Evasion until you are first hit in a combat',
    'secondary_armour': 'Gain {value}% of this item\'s Base Defence as extra Armour',
    'secondary_evasion': 'Gain {value}% of this item\'s Base Defence as extra Evasion',
    'secondary_energy_shield': 'Gain {value}% of this item\'s Base Defence as extra Energy Shield',
    'siphon_damage_on_kill': 'Gain {value}% of a slain enemy\'s Base Damage as Added Damage until the fight ends',
    'siphon_health_on_kill': 'Heal {value}% of a slain enemy\'s Maximum Health on kill',
    'siphon_speed_on_kill': 'Gain {value}% of a slain enemy\'s Speed until the fight ends (up to your own Base Speed)',
    'siphon_crit_chance_on_kill': 'Each kill grants a tenth of {value}% Critical Chance until the fight ends (up to 10 kills)',
    'siphon_crit_damage_on_kill': 'Each kill grants a tenth of {value}% Critical Multiplier until the fight ends (up to 10 kills)',
    'chance_to_cleanse_on_kill': '{value}% Chance to Cleanse a Negative Status Effect on kill',
    'chance_to_cleanse_on_turn_start': '{value}% Chance to Cleanse a Negative Status Effect at the start of your turn',
    'block_chance_gain_on_damage_taken': 'Gain {value}% Block Chance each time you take damage, lost when you block',
    'stamina_refund_on_block': 'Blocking refunds {value}% of the Stamina you spent that turn',
    'chance_to_reflect_status_on_block': '{value}% Chance to reflect a Negative Status Effect back at the attacker when you block',
    'chance_to_deal_double_damage': '{value}% Chance to Deal Double Damage',
    'damage_increase_vs_bleeding': '{value}% Increased Damage against Bleeding enemies',
    'damage_increase_vs_burning': '{value}% Increased Damage against Burning enemies',
    'damage_increase_vs_poisoned': '{value}% Increased Damage against Poisoned enemies',
    'damage_increase_vs_cursed': '{value}% Increased Damage against Cursed enemies',
    'damage_increase_vs_full_hp': '{value}% Increased Damage against enemies at Full Health',
    'damage_increase_per_enemy_status_effect': '{value}% Increased Damage per Negative Status Effect on the enemy',
    'damage_after_blocking': '{value}% Increased Damage on your next hit after blocking',
    'chance_to_apply_random_status': '{value}% Chance to apply a random Status Effect on hit',
    'first_hit_damage_reduction': '{value}% Less Damage Taken from the first hit each combat',
    'chance_to_ignore_resistance': '{value}% Chance for your hits to ignore enemy Resistances',
    'crit_chance_vs_debuffed': '+{value}% Critical Chance against enemies with a Negative Status Effect',
    'chance_to_reflect_debuff': '{value}% Chance to reflect Negative Status Effects back at the attacker',
    'stamina_cost_reduction_high_stamina': '{value}% Reduced Stamina Costs while above 50% Stamina',
    'consumable_effect_increase': '{value}% Increased Effect of Consumables',
    'shield_generation_effect_increase': '{value}% Increased effect of Shield Generation',
    'slow_magnitude_reduction': 'Slows applied to you are {value}% weaker',
}
STATS.add('less_damage_taken', bonus=True, phrase='{value}% Less Damage Taken')
for _key, _phrase in _MARKET_PHRASES.items():
    STATS.add(_key, phrase=_phrase)

# stats an entity's Permanent and Temporary blocks can be adjusted by, on top of damage type resistances
ADJUSTABLE_STATS = (
    'speed', 'crit_chance', 'crit_multi', 'stun_avoidance', 'crit_resistance', 'resistance_penetration', 'chance_to_block',
    'enemy_rarity', 'healing_magnitude', 'ailment_avoidance', 'lifesteal', 'damage_reduction', 'increased_defenses',
    'chance_to_bleed', 'chance_to_multihit', 'chance_to_apply_vulnerable', 'chance_to_apply_exposed', 'chance_to_stun',
    'added_multihits', 'hp_regen', 'stamina_regen', 'added_damage', 'increased_damage', 'increased_health', 'added_health', 'thorns',
    'execute_threshold', 'less_damage_taken', 'added_armour', 'added_evasion', 'added_energy_shield', 'increased_armour',
    'increased_evasion', 'increased_energy_shield', 'increased_crit_chance', 'increased_crit_multi', 'increased_damage_reduction',
    *INCREASED_DAMAGE_STATS,
)

def adjustableDefaults() -> Dict[str, float]:
    return {**{t: 0 for t in DAMAGE_TYPES}, **{f'max_{t}': 0 for t in DAMAGE_TYPES}, **{key: 0 for key in ADJUSTABLE_STATS}}

ADJUSTABLE_KEYS = frozenset(adjustableDefaults())

def registryKey(legacyKey: str) -> str:
    """registry name of a key from the Permanent/Temporary blocks, which names resistances after damage type"""
    if legacyKey in DAMAGE_TYPES:
        return f'{legacyKey}_resistance'
    if legacyKey.startswith('max_') and legacyKey[4:] in DAMAGE_TYPES:
        return f'{legacyKey}_resistance'
    return legacyKey

