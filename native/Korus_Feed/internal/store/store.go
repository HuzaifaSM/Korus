package store

import (
	"database/sql"
	"encoding/json"
	"fmt"
	"strconv"
	"strings"

	_ "modernc.org/sqlite"

	"korusfeed/internal/item"
)

const schema = `
CREATE TABLE IF NOT EXISTS items (
	id TEXT PRIMARY KEY,
	name TEXT NOT NULL,
	player TEXT NOT NULL,
	slot TEXT NOT NULL,
	rarity TEXT NOT NULL,
	level INTEGER NOT NULL,
	base_item TEXT NOT NULL,
	mastery INTEGER NOT NULL,
	destabilised INTEGER NOT NULL,
	implicits TEXT NOT NULL,
	destabilised_affixes TEXT NOT NULL,
	damage INTEGER NOT NULL,
	base_damage INTEGER NOT NULL,
	damage_type TEXT NOT NULL,
	two_handed INTEGER NOT NULL,
	base_type TEXT NOT NULL,
	defense_value INTEGER NOT NULL,
	base_defense_value INTEGER NOT NULL,
	defense_type TEXT NOT NULL,
	durability REAL NOT NULL,
	max_durability REAL NOT NULL,
	entropy REAL NOT NULL,
	max_entropy REAL NOT NULL,
	entropy_resistance REAL NOT NULL,
	entropy_locked INTEGER NOT NULL,
	entropy_preserved INTEGER NOT NULL,
	num_preserved INTEGER NOT NULL,
	max_preservations INTEGER NOT NULL,
	mythic_affix TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS affixes (
	item_id TEXT NOT NULL REFERENCES items(id),
	name TEXT NOT NULL,
	stat TEXT NOT NULL,
	kind TEXT NOT NULL,
	tier INTEGER NOT NULL,
	min_roll REAL NOT NULL,
	max_roll REAL NOT NULL,
	base_value REAL NOT NULL,
	mastery INTEGER NOT NULL,
	is_percent INTEGER NOT NULL,
	categories TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS item_snapshots (
	feed_id TEXT NOT NULL,
	event TEXT NOT NULL,
	created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
	item_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS players (
	save_num INTEGER PRIMARY KEY,
	name TEXT NOT NULL,
	class_name TEXT NOT NULL,
	ascendancy TEXT NOT NULL,
	level INTEGER NOT NULL,
	player_json TEXT NOT NULL,
	updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
);
`

const ItemsPerPage = 20
const PlayersPerPage = 20
const EquipmentStoragePerPage = 20

type Filter struct {
	Name        string
	Player      string
	Rarity      string
	Slot        string
	Stat        string
	MinDamage   string
	MinDefense  string
	Level       string
	LevelMode   string
	DefenseType string
	BaseType    string
	SortBy      string
	SortDir     string
	Page        int
}

type Store struct {
	db *sql.DB
}

type Snapshot struct {
	Event     string    `json:"event"`
	CreatedAt string    `json:"created_at"`
	Item      item.Item `json:"item"`
}

func Open(path string) (*Store, error) {
	db, err := sql.Open("sqlite", path)
	if err != nil {
		return nil, err
	}

	if _, err := db.Exec(`PRAGMA journal_mode=WAL; PRAGMA busy_timeout=5000;`); err != nil {
		return nil, err
	}

	if _, err := db.Exec(schema); err != nil {
		return nil, err
	}

	if _, err := db.Exec(`CREATE INDEX IF NOT EXISTS idx_affixes_item_id ON affixes(item_id);`); err != nil {
		return nil, err
	}

	return &Store{db: db}, nil
}

func (s *Store) Search(f Filter) ([]item.Item, int, error) {
	where := "WHERE 1=1"
	var args []any

	if f.Name != "" {
		where += " AND LOWER(name) LIKE '%' || LOWER(?) || '%'"
		args = append(args, f.Name)
	}
	if f.Player != "" {
		where += " AND LOWER(player) LIKE '%' || LOWER(?) || '%'"
		args = append(args, f.Player)
	}
	if f.Rarity != "" {
		where += " AND rarity = ?"
		args = append(args, f.Rarity)
	}
	if f.Slot != "" {
		where += " AND LOWER(slot) LIKE '%' || LOWER(?) || '%'"
		args = append(args, f.Slot)
	}
	if f.Stat != "" {
		where += `AND (
			id in (SELECT item_id FROM affixes WHERE LOWER(stat) LIKE '%' || LOWER(?) || '%')
			OR EXISTS (
				SELECT 1 FROM json_each(IMPLICITS)
				WHERE LOWER(json_extract(value, '$.stat')) LIKE '%' || LOWER(?) || '%'	
			)
		)`
		args = append(args, f.Stat)
	}
	if f.MinDamage != "" {
		if minDamage, err := strconv.Atoi(f.MinDamage); err == nil {
			where += " AND damage >= ?"
			args = append(args, minDamage)
		}
	}
	if f.MinDefense != "" {
		if minDefense, err := strconv.Atoi(f.MinDefense); err == nil {
			where += " AND defense_value >= ?"
			args = append(args, minDefense)
		}
	}
	if f.Level != "" {
		if level, err := strconv.Atoi(f.Level); err == nil {
			if f.LevelMode == "max" {
				where += " AND level <= ?"
			} else {
				where += " AND LEVEL >= ?"
			}
			args = append(args, level)
		}
	}
	if f.DefenseType != "" {
		where += " AND defense_type = ?"
		args = append(args, f.DefenseType)
	}
	if f.BaseType != "" {
		where += " AND base_type = ?"
		args = append(args, f.BaseType)
	}

	var total int
	if err := s.db.QueryRow("SELECT COUNT(*) FROM items "+where, args...).Scan(&total); err != nil {
		return nil, 0, err
	}

	dir := "DESC"
	if f.SortDir == "asc" {
		dir = "ASC"
	}
	orderBy := ""
	switch f.SortBy {
	case "rarity":
		orderBy += ` ORDER BY CASE rarity
			WHEN 'common' THEN 1 WHEN 'uncommon' THEN 2 WHEN 'rare' THEN 3
			WHEN 'epic' THEN 4 WHEN 'legendary' THEN 5
			WHEN 'mythic' THEN 6 WHEN 'blank' THEN 6 ELSE 0 END ` + dir
	case "level":
		orderBy += " ORDER BY level " + dir
	}

	page := f.Page
	if page < 1 {
		page = 1
	}
	offset := (page - 1) * ItemsPerPage

	query := `SELECT id, name, player, slot, rarity, level, base_item, mastery, destabilised, implicits, destabilised_affixes, damage, base_damage, damage_type, two_handed, base_type, defense_value, base_defense_value, defense_type, durability, max_durability, entropy, max_entropy, entropy_resistance, entropy_locked, entropy_preserved, num_preserved, max_preservations, mythic_affix FROM items ` + where + orderBy + " LIMIT ? OFFSET ?"
	queryArgs := append(append([]any{}, args...), ItemsPerPage, offset)

	rows, err := s.db.Query(query, queryArgs...)
	if err != nil {
		return nil, 0, err
	}
	defer rows.Close()

	var items []item.Item
	index := make(map[string]int)

	for rows.Next() {
		var it item.Item
		var implicitsJSON, destabilisedJSON, mythicAffixJSON string
		if err := rows.Scan(&it.ID, &it.Name, &it.Player, &it.Slot, &it.Rarity, &it.Level, &it.BaseItem, &it.Mastery, &it.Destabilised, &implicitsJSON, &destabilisedJSON, &it.Damage, &it.BaseDamage, &it.DamageType, &it.TwoHanded, &it.BaseType, &it.DefenseValue, &it.BaseDefenseValue, &it.DefenseType, &it.Durability, &it.MaxDurability, &it.Entropy, &it.MaxEntropy, &it.EntropyResistance, &it.EntropyLocked, &it.EntropyPreserved, &it.NumPreserved, &it.MaxPreservations, &mythicAffixJSON); err != nil {
			return nil, 0, err
		}
		if err := json.Unmarshal([]byte(implicitsJSON), &it.Implicits); err != nil {
			return nil, 0, err
		}
		if err := json.Unmarshal([]byte(destabilisedJSON), &it.DestabilisedAffixes); err != nil {
			return nil, 0, err
		}
		if err := json.Unmarshal([]byte(mythicAffixJSON), &it.MythicAffix); err != nil {
			return nil, 0, err
		}
		index[it.ID] = len(items)
		items = append(items, it)
	}
	if err := rows.Err(); err != nil {
		return nil, 0, err
	}
	if len(items) == 0 {
		return items, total, nil
	}

	placeholders := make([]string, len(items))
	affixArgs := make([]any, len(items))
	for i, it := range items {
		placeholders[i] = "?"
		affixArgs[i] = it.ID
	}

	affixQuery := fmt.Sprintf(
		`SELECT item_id, name, stat, kind, tier, min_roll, max_roll, base_value, mastery, is_percent, categories
		FROM affixes WHERE item_id IN (%s)`,
		strings.Join(placeholders, ","),
	)

	affixRows, err := s.db.Query(affixQuery, affixArgs...)
	if err != nil {
		return nil, 0, err
	}
	defer affixRows.Close()

	for affixRows.Next() {
		var itemID, categoriesJSON string
		var a item.Affix
		if err := affixRows.Scan(&itemID, &a.Name, &a.Stat, &a.Kind, &a.Tier, &a.MinRoll, &a.MaxRoll, &a.BaseValue, &a.Mastery, &a.IsPercent, &categoriesJSON); err != nil {
			return nil, 0, err
		}
		if err := json.Unmarshal([]byte(categoriesJSON), &a.Categories); err != nil {
			return nil, 0, err
		}
		i := index[itemID]
		items[i].Affixes = append(items[i].Affixes, a)
	}
	if err := affixRows.Err(); err != nil {
		return nil, 0, err
	}

	return items, total, nil
}

func (s *Store) Get(id string) (*item.Item, error) {
	var it item.Item
	var implicitsJSON, destabilisedJSON, mythicAffixJSON string
	err := s.db.QueryRow(
		`SELECT id, name, player, slot, rarity, level, base_item, mastery, destabilised, implicits, destabilised_affixes, damage, base_damage, damage_type, two_handed, base_type, defense_value, base_defense_value, defense_type, durability, max_durability, entropy, max_entropy, entropy_resistance, entropy_locked, entropy_preserved, num_preserved, max_preservations, mythic_affix FROM items WHERE id = ?`,
		id,
	).Scan(&it.ID, &it.Name, &it.Player, &it.Slot, &it.Rarity, &it.Level, &it.BaseItem, &it.Mastery, &it.Destabilised, &implicitsJSON, &destabilisedJSON, &it.Damage, &it.BaseDamage, &it.DamageType, &it.TwoHanded, &it.BaseType, &it.DefenseValue, &it.BaseDefenseValue, &it.DefenseType, &it.Durability, &it.MaxDurability, &it.Entropy, &it.MaxEntropy, &it.EntropyResistance, &it.EntropyLocked, &it.EntropyPreserved, &it.NumPreserved, &it.MaxPreservations, &mythicAffixJSON)
	if err == sql.ErrNoRows {
		return nil, nil
	}
	if err != nil {
		return nil, err
	}
	if err := json.Unmarshal([]byte(implicitsJSON), &it.Implicits); err != nil {
		return nil, err
	}
	if err := json.Unmarshal([]byte(destabilisedJSON), &it.DestabilisedAffixes); err != nil {
		return nil, err
	}
	if err := json.Unmarshal([]byte(mythicAffixJSON), &it.MythicAffix); err != nil {
		return nil, err
	}

	rows, err := s.db.Query(
		`SELECT name, stat, kind, tier, min_roll, max_roll, base_value, mastery, is_percent, categories FROM affixes WHERE item_id = ?`,
		id,
	)
	if err != nil {
		return nil, err
	}
	defer rows.Close()

	for rows.Next() {
		var categoriesJSON string
		var a item.Affix
		if err := rows.Scan(&a.Name, &a.Stat, &a.Kind, &a.Tier, &a.MinRoll, &a.MaxRoll, &a.BaseValue, &a.Mastery, &a.IsPercent, &categoriesJSON); err != nil {
			return nil, err
		}
		if err := json.Unmarshal([]byte(categoriesJSON), &a.Categories); err != nil {
			return nil, err
		}
		it.Affixes = append(it.Affixes, a)
	}
	if err := rows.Err(); err != nil {
		return nil, err
	}

	return &it, nil
}

func (s *Store) Save(it item.Item) error {
	tx, err := s.db.Begin()
	if err != nil {
		return err
	}
	defer tx.Rollback()

	implicitsJSON, err := json.Marshal(it.Implicits)
	if err != nil {
		return err
	}
	destabilisedJSON, err := json.Marshal(it.DestabilisedAffixes)
	if err != nil {
		return err
	}
	mythicAffixJSON, err := json.Marshal(it.MythicAffix)
	if err != nil {
		return err
	}

	_, err = tx.Exec(
		`INSERT INTO items (id, name, player, slot, rarity, level, base_item, mastery, destabilised, implicits, destabilised_affixes, damage, base_damage, damage_type, two_handed, base_type, defense_value, base_defense_value, defense_type, durability, max_durability, entropy, max_entropy, entropy_resistance, entropy_locked, entropy_preserved, num_preserved, max_preservations, mythic_affix)
		 VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
		 ON CONFLICT(id) DO UPDATE SET
			name = excluded.name,
			player = excluded.player,
			slot = excluded.slot,
			rarity = excluded.rarity,
			level = excluded.level,
			base_item = excluded.base_item,
			mastery = excluded.mastery,
			destabilised = excluded.destabilised,
			implicits = excluded.implicits,
			destabilised_affixes = excluded.destabilised_affixes,
			damage = excluded.damage,
			base_damage = excluded.base_damage,
			damage_type = excluded.damage_type,
			two_handed = excluded.two_handed,
			base_type = excluded.base_type,
			defense_value = excluded.defense_value,
			base_defense_value = excluded.base_defense_value,
			defense_type = excluded.defense_type,
			durability = excluded.durability,
			max_durability = excluded.max_durability,
			entropy = excluded.entropy,
			max_entropy = excluded.max_entropy,
			entropy_resistance = excluded.entropy_resistance,
			entropy_locked = excluded.entropy_locked,
			entropy_preserved = excluded.entropy_preserved,
			num_preserved = excluded.num_preserved,
			max_preservations = excluded.max_preservations,
			mythic_affix = excluded.mythic_affix`,
		it.ID, it.Name, it.Player, it.Slot, it.Rarity, it.Level, it.BaseItem, it.Mastery, it.Destabilised, string(implicitsJSON), string(destabilisedJSON),
		it.Damage, it.BaseDamage, it.DamageType, it.TwoHanded, it.BaseType, it.DefenseValue, it.BaseDefenseValue, it.DefenseType,
		it.Durability, it.MaxDurability, it.Entropy, it.MaxEntropy, it.EntropyResistance, it.EntropyLocked, it.EntropyPreserved, it.NumPreserved, it.MaxPreservations,
		string(mythicAffixJSON),
	)
	if err != nil {
		return err
	}

	if _, err := tx.Exec(`DELETE FROM affixes WHERE item_id = ?`, it.ID); err != nil {
		return err
	}

	for _, a := range it.Affixes {
		categoriesJSON, err := json.Marshal(a.Categories)
		if err != nil {
			return err
		}
		_, err = tx.Exec(
			`INSERT INTO affixes (item_id, name, stat, kind, tier, min_roll, max_roll, base_value, mastery, is_percent, categories)
			 VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)`,
			it.ID, a.Name, a.Stat, a.Kind, a.Tier, a.MinRoll, a.MaxRoll, a.BaseValue, a.Mastery, a.IsPercent, string(categoriesJSON),
		)
		if err != nil {
			return err
		}
	}

	return tx.Commit()
}

func (s *Store) SaveSnapshot(feedId, event string, it item.Item) error {
	itemJSON, err := json.Marshal(it)
	if err != nil {
		return err
	}

	_, err = s.db.Exec(
		`INSERT INTO item_snapshots (feed_id, event, item_json) VALUES (?, ?, ?)`,
		feedId, event, string(itemJSON),
	)
	return err
}

func (s *Store) GetHistory(feedId string) ([]Snapshot, error) {
	rows, err := s.db.Query(
		`SELECT event, strftime('%Y-%m%d %H:%M:%S', created_at), item_json FROM item_snapshots WHERE feed_id = ? ORDER BY created_at ASC, rowid ASC`,
		feedId,
	)
	if err != nil {
		return nil, err
	}
	defer rows.Close()

	var snapshots []Snapshot
	for rows.Next() {
		var snap Snapshot
		var itemJSON string
		if err := rows.Scan(&snap.Event, &snap.CreatedAt, &itemJSON); err != nil {
			return nil, err
		}
		if err := json.Unmarshal([]byte(itemJSON), &snap.Item); err != nil {
			return nil, err
		}
		snapshots = append(snapshots, snap)
	}
	if err := rows.Err(); err != nil {
		return nil, err
	}

	return snapshots, nil
}
