package item

type Rarity string

const (
	RarityCommon    Rarity = "common"
	RarityUncommon  Rarity = "uncommon"
	RarityRare      Rarity = "rare"
	RarityEpic      Rarity = "epic"
	RarityLegendary Rarity = "legendary"
	RarityMythic    Rarity = "mythic"
	RarityBlank     Rarity = "blank"
)

type Slot string

const (
	SlotWeapon  Slot = "weapon"
	SlotOffhand Slot = "offhand"
	SlotHead    Slot = "head"
	SlotChest   Slot = "chest"
	SlotLegs    Slot = "legs"
	SlotFeet    Slot = "feet"
	SlotRing    Slot = "ring"
	SlotAmulet  Slot = "amulet"
	SlotSigil   Slot = "sigil"
)

type AffixKind string

const (
	AffixPrefix AffixKind = "prefix"
	AffixSuffix AffixKind = "suffix"
)

type Implicit struct {
	Stat      string  `json:"stat"`
	Value     float64 `json:"value"`
	IsPercent bool    `json:"is_percent"`
}

type Affix struct {
	Name       string    `json:"name"`
	Stat       string    `json:"stat"`
	Kind       AffixKind `json:"kind"`
	Tier       int       `json:"tier"`
	MinRoll    float64   `json:"min_roll"`
	MaxRoll    float64   `json:"max_roll"`
	BaseValue  float64   `json:"base_value"`
	Mastery    int       `json:"mastery"`
	IsPercent  bool      `json:"is_percent"`
	Categories []string  `json:"categories"`
}

type DestabilisedAffix struct {
	Name      string  `json:"name"`
	Stat      string  `json:"stat"`
	Value     float64 `json:"value"`
	IsPercent bool    `json:"is_percent"`
}

type MythicAffix struct {
	Name  string    `json:"name"`
	Kind  AffixKind `json:"kind"`
	Lines []string  `json:"lines"`
}

func (a Affix) Value() float64 {
	return a.BaseValue * (1 + float64(a.Mastery)/100)
}

type Item struct {
	ID                  string              `json:"id"`
	Name                string              `json:"name"`
	Player              string              `json:"player"`
	Slot                Slot                `json:"slot"`
	Rarity              Rarity              `json:"rarity"`
	Level               int                 `json:"level"`
	BaseItem            string              `json:"base_item"`
	Mastery             int                 `json:"mastery"`
	Destabilised        bool                `json:"destabilised"`
	Affixes             []Affix             `json:"affixes"`
	Implicits           []Implicit          `json:"implicits"`
	DestabilisedAffixes []DestabilisedAffix `json:"destabilised_affixes"`
	Damage              int                 `json:"damage"`
	BaseDamage          int                 `json:"base_damage"`
	DamageType          string              `json:"damage_type"`
	TwoHanded           bool                `json:"two_handed"`
	BaseType            string              `json:"base_type"`
	DefenseValue        int                 `json:"defense_value"`
	BaseDefenseValue    int                 `json:"base_defense_value"`
	DefenseType         string              `json:"defense_type"`
	Durability          float64             `json:"durability"`
	MaxDurability       float64             `json:"max_durability"`
	Entropy             float64             `json:"entropy"`
	MaxEntropy          float64             `json:"max_entropy"`
	EntropyResistance   float64             `json:"entropy_resistance"`
	EntropyLocked       bool                `json:"entropy_locked"`
	EntropyPreserved    bool                `json:"entropy_preserved"`
	NumPreserved        int                 `json:"num_preserved"`
	MaxPreservations    int                 `json:"max_preservations"`
	MythicAffix         *MythicAffix        `json:"mythic_affix"`
}
