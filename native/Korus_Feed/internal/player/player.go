package player

import (
	"korusfeed/internal/item"
)

type Rune struct {
	Key           string  `json:"key"`
	Name          string  `json:"name"`
	Description   string  `json:"description"`
	EntropyAdded  float64 `json:"entropy_added"`
	MinAffixLevel int     `json:"min_affix_level"`
	MinAffixTier  int     `json:"min_affix_tier"`
	MinItemLevel  int     `json:"min_item_level"`
	MaxTierDelta  int     `json:"max_tier_delta"`
	Quantity      int     `json:"quantity"`
}

type Consumable struct {
	Name        string  `json:"name"`
	HealPercent float64 `json:"heal_percent"`
}

type Station struct {
	Name            string         `json:"name"`
	Level           int            `json:"level"`
	ResourcesNeeded map[string]int `json:"resources_needed"`
	NextLevelBonus  string         `json:"next_level_bonus"`
}

type Camp struct {
	Campfire   Station `json:"campfire"`
	Forge      Station `json:"forge"`
	Market     Station `json:"market"`
	QuestBoard Station `json:"quest_board"`
	Shrine     Station `json:"shrine"`
}

type GameInfo struct {
	AreaLevel    int    `json:"area_level"`
	BattlesWon   int    `json:"battles_won"`
	Difficulty   string `json:"difficulty"`
	HardcoreMode bool   `json:"hardcore_mode"`
}

type Player struct {
	SaveNum               int                            `json:"save_num"`
	Name                  string                         `json:"name"`
	ClassName             string                         `json:"class_name"`
	ClassDescription      string                         `json:"class_description"`
	Ascendancy            string                         `json:"ascendancy"`
	AscendancyDescription string                         `json:"ascendancy_description"`
	Level                 int                            `json:"level"`
	XP                    int                            `json:"xp"`
	XPToNextLevel         int                            `json:"xp_to_next_level"`
	MaxLevel              int                            `json:"max_level"`
	Gold                  int                            `json:"gold"`
	MaxHealth             int                            `json:"max_health"`
	BaseHealth            int                            `json:"base_health"`
	Health                int                            `json:"health"`
	MaxStamina            int                            `json:"max_stamina"`
	BaseMaxStamina        int                            `json:"base_max_stamina"`
	Stamina               int                            `json:"stamina"`
	BaseDamage            int                            `json:"base_damage"`
	DamageType            string                         `json:"damage_type"`
	BaseSpeed             float64                        `json:"base_speed"`
	Stats                 map[string]any                 `json:"stats"`
	Equipped              map[string]item.Item           `json:"equipped"`
	EquipmentStorage      []item.Item                    `json:"equipment_storage"`
	CraftingInventory     []Rune                         `json:"crafting_inventory"`
	Inventory             map[string]int                 `json:"inventory"`
	Consumable            Consumable                     `json:"consumable"`
	Camp                  *Camp                          `json:"camp"`
	Game                  *GameInfo                      `json:"game"`
}
