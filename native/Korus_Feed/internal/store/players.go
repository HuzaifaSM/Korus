package store

import (
	"database/sql"
	"encoding/json"

	"korusfeed/internal/player"
)

type PlayerFilter struct {
	Name       string
	ClassName  string
	Ascendancy string
	Page       int
}

type PlayerSummary struct {
	SaveNum    int    `json:"save_num"`
	Name       string `json:"name"`
	ClassName  string `json:"class_name"`
	Ascendancy string `json:"ascendancy"`
	Level      int    `json:"level"`
	UpdatedAt  string `json:"updated_at"`
}

func (s *Store) SavePlayer(p player.Player) error {
	playerJSON, err := json.Marshal(p)
	if err != nil {
		return err
	}

	_, err = s.db.Exec(
		`INSERT INTO players (save_num, name, class_name, ascendancy, level, player_json, updated_at)
		 VALUES (?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
		 ON CONFLICT(save_num) DO UPDATE SET
			name = excluded.name,
			class_name = excluded.class_name,
			ascendancy = excluded.ascendancy,
			level = excluded.level,
			player_json = excluded.player_json,
			updated_at = CURRENT_TIMESTAMP`,
		p.SaveNum, p.Name, p.ClassName, p.Ascendancy, p.Level, string(playerJSON),
	)
	return err
}

func (s *Store) GetPlayer(saveNum int) (*player.Player, error) {
	var playerJSON string
	err := s.db.QueryRow(`SELECT player_json FROM players WHERE save_num = ?`, saveNum).Scan(&playerJSON)
	if err == sql.ErrNoRows {
		return nil, nil
	}
	if err != nil {
		return nil, err
	}

	var p player.Player
	if err := json.Unmarshal([]byte(playerJSON), &p); err != nil {
		return nil, err
	}

	for slot, equip := range p.Equipped {
		equip.Player = p.Name
		p.Equipped[slot] = equip
	}
	for i := range p.EquipmentStorage {
		p.EquipmentStorage[i].Player = p.Name
	}

	return &p, nil
}

func (s *Store) SearchPlayers(f PlayerFilter) ([]PlayerSummary, int, error) {
	where := "WHERE 1=1"
	var args []any

	if f.Name != "" {
		where += " AND LOWER(name) LIKE '%' || LOWER(?) || '%'"
		args = append(args, f.Name)
	}
	if f.ClassName != "" {
		where += " AND LOWER(class_name) LIKE '%' || LOWER(?) || '%'"
		args = append(args, f.ClassName)
	}
	if f.Ascendancy != "" {
		where += " AND LOWER(ascendancy) LIKE '%' || LOWER(?) || '%'"
		args = append(args, f.Ascendancy)
	}

	var total int
	if err := s.db.QueryRow("SELECT COUNT(*) FROM players "+where, args...).Scan(&total); err != nil {
		return nil, 0, err
	}

	page := f.Page
	if page < 1 {
		page = 1
	}
	offset := (page - 1) * PlayersPerPage

	query := "SELECT save_num, name, class_name, ascendancy, level, strftime('%Y-%m-%d %H:%M:%S', updated_at) FROM players " + where + " ORDER BY updated_at DESC LIMIT ? OFFSET ?"
	queryArgs := append(append([]any{}, args...), PlayersPerPage, offset)

	rows, err := s.db.Query(query, queryArgs...)
	if err != nil {
		return nil, 0, err
	}
	defer rows.Close()

	var summaries []PlayerSummary
	for rows.Next() {
		var p PlayerSummary
		if err := rows.Scan(&p.SaveNum, &p.Name, &p.ClassName, &p.Ascendancy, &p.Level, &p.UpdatedAt); err != nil {
			return nil, 0, err
		}
		summaries = append(summaries, p)
	}
	if err := rows.Err(); err != nil {
		return nil, 0, err
	}

	return summaries, total, nil
}
