// TO RUN: go run ./cmd/server

package main

import (
	"fmt"
	"html/template"
	"log"
	"math"
	"net/http"
	"net/url"
	"slices"
	"strconv"
	"strings"

	"korusfeed/internal/api"
	"korusfeed/internal/hub"
	"korusfeed/internal/ingest"
	"korusfeed/internal/item"
	"korusfeed/internal/player"
	"korusfeed/internal/store"
)

var templates = template.Must(template.New("index.html").Funcs(template.FuncMap{
	"titleCase":      titleCase,
	"categoryColour": categoryColour,
	"percent":        percent,
	"sub":            sub,
}).ParseFiles(
	"templates/homepage.html",
	"templates/index.html",
	"templates/item_list.html",
	"templates/item_card.html",
	"templates/styles.html",
	"templates/history.html",
	"templates/players_index.html",
	"templates/players_list.html",
	"templates/player_card.html",
	"templates/player_detail.html",
	"templates/crafting_inventory.html",
))

func percent(v float64) int {
	return int(math.Round(v * 100))
}

func sub(a, b int) int {
	return a - b
}

func titleCase(v any) string {
	s := fmt.Sprint(v)
	s = strings.ReplaceAll(s, "_", " ")
	words := strings.Fields(s)
	for i, w := range words {
		words[i] = strings.ToUpper(w[:1]) + strings.ToLower(w[1:])
	}
	return strings.Join(words, " ")
}

var statColourMatches = []struct {
	keyword string
	class   string
}{
	{"fire", "stat-fire"},
	{"cold", "stat-cold"},
	{"lightning", "stat-lightning"},
	{"dark", "stat-dark"},
	{"holy", "stat-holy"},
	{"arcane", "stat-arcane"},
	{"earth", "stat-earth"},
	{"chaos", "stat-chaos"},
	{"psychic", "stat-psychic"},
	{"ethereal", "stat-ethereal"},
	{"divine", "stat-divine"},
	{"elemental", "stat-elemental"},
	{"all_resistance", "stat-all"},
	{"crit", "stat-critical"},
	{"entropy", "stat-entropy"},
	{"durability", "stat-durability"},
	{"resistance", "stat-resistance"},
	{"multihit", "stat-multihit"},
	{"xp", "stat-xp"},
	{"gold", "stat-gold"},
	{"health", "stat-health"},
	{"hp_", "stat-health"},
	{"heal", "stat-heal"},
	{"stamina", "stat-stamina"},
	{"speed", "stat-speed"},
	{"damage", "stat-damage"},
	{"armour", "stat-armour"},
	{"evasion", "stat-evasion"},
	{"energy_shield", "stat-energy-shield"},
	{"quantity", "stat-loot"},
	{"rarity", "stat-loot"},
}

func categoryColour(stat string, categories []string) string {
	for _, m := range statColourMatches {
		if strings.Contains(stat, m.keyword) {
			return m.class
		}
	}

	switch {
	case slices.Contains(categories, "offensive"):
		return "cat-offensive"
	case slices.Contains(categories, "defensive"):
		return "cat-defensive"
	case slices.Contains(categories, "crafting"):
		return "cat-crafting"
	case slices.Contains(categories, "utility"):
		return "cat-utility"
	default:
		return "cat-neutral"
	}
}

func homepageHandler(w http.ResponseWriter, r *http.Request) {
	templates.ExecuteTemplate(w, "homepage.html", nil)
}

func indexHandler(w http.ResponseWriter, r *http.Request) {
	templates.ExecuteTemplate(w, "index.html", nil)
}

func itemListHandler(s *store.Store, w http.ResponseWriter, r *http.Request) {
	query := r.URL.Query()

	page, _ := strconv.Atoi(query.Get("page"))
	if page < 1 {
		page = 1
	}

	f := store.Filter{
		Name:        query.Get("name"),
		Player:      query.Get("player"),
		Rarity:      query.Get("rarity"),
		Slot:        query.Get("slot"),
		Stat:        query.Get("stat"),
		MinDamage:   query.Get("min_damage"),
		MinDefense:  query.Get("min_defense"),
		Level:       query.Get("level"),
		LevelMode:   query.Get("level_mode"),
		DefenseType: query.Get("defense_type"),
		BaseType:    query.Get("base_type"),
		SortBy:      query.Get("sort_by"),
		SortDir:     query.Get("sort_dir"),
		Page:        page,
	}

	items, total, err := s.Search(f)
	if err != nil {
		http.Error(w, err.Error(), http.StatusInternalServerError)
		return
	}

	totalPages := (total + store.ItemsPerPage - 1) / store.ItemsPerPage
	if totalPages < 1 {
		totalPages = 1
	}

	data := struct {
		Items      []item.Item
		Page       int
		TotalPages int
		PrevURL    string
		NextURL    string
	}{
		Items:      items,
		Page:       page,
		TotalPages: totalPages,
		PrevURL:    "/items/html?" + cloneQueryWithPage(query, page-1),
		NextURL:    "/items/html?" + cloneQueryWithPage(query, page+1),
	}

	templates.ExecuteTemplate(w, "item_list.html", data)
}

func cloneQueryWithPage(q url.Values, page int) string {
	clone := url.Values{}
	for k, v := range q {
		clone[k] = v
	}
	clone.Set("page", strconv.Itoa(page))
	return clone.Encode()
}

func historyHandler(s *store.Store, w http.ResponseWriter, r *http.Request) {
	id := r.PathValue("id")

	history, err := s.GetHistory(id)
	if err != nil {
		http.Error(w, err.Error(), http.StatusInternalServerError)
		return
	}

	templates.ExecuteTemplate(w, "history.html", history)
}

func playersIndexHandler(w http.ResponseWriter, r *http.Request) {
	templates.ExecuteTemplate(w, "players_index.html", nil)
}

func playerListHandler(s *store.Store, w http.ResponseWriter, r *http.Request) {
	query := r.URL.Query()

	page, _ := strconv.Atoi(query.Get("page"))
	if page < 1 {
		page = 1
	}

	f := store.PlayerFilter{
		Name:       query.Get("name"),
		ClassName:  query.Get("class_name"),
		Ascendancy: query.Get("ascendancy"),
		Page:       page,
	}

	summaries, total, err := s.SearchPlayers(f)
	if err != nil {
		http.Error(w, err.Error(), http.StatusInternalServerError)
		return
	}

	totalPages := (total + store.PlayersPerPage - 1) / store.PlayersPerPage
	if totalPages < 1 {
		totalPages = 1
	}

	data := struct {
		Players    []store.PlayerSummary
		Page       int
		TotalPages int
		PrevURL    string
		NextURL    string
	}{
		Players:    summaries,
		Page:       page,
		TotalPages: totalPages,
		PrevURL:    "/players/html?" + cloneQueryWithPage(query, page-1),
		NextURL:    "/players/html?" + cloneQueryWithPage(query, page+1),
	}

	templates.ExecuteTemplate(w, "players_list.html", data)
}

func playerDetailHandler(s *store.Store, w http.ResponseWriter, r *http.Request) {
	saveNum, err := strconv.Atoi(r.PathValue("id"))
	if err != nil {
		http.NotFound(w, r)
		return
	}

	p, err := s.GetPlayer(saveNum)
	if err != nil {
		http.Error(w, err.Error(), http.StatusInternalServerError)
		return
	}
	if p == nil {
		http.NotFound(w, r)
		return
	}

	page, _ := strconv.Atoi(r.URL.Query().Get("page"))
	if page < 1 {
		page = 1
	}

	totalStoragePages := (len(p.EquipmentStorage) + store.EquipmentStoragePerPage - 1) / store.EquipmentStoragePerPage
	if totalStoragePages < 1 {
		totalStoragePages = 1
	}
	if page > totalStoragePages {
		page = totalStoragePages
	}

	start := (page - 1) * store.EquipmentStoragePerPage
	end := start + store.EquipmentStoragePerPage
	if end > len(p.EquipmentStorage) {
		end = len(p.EquipmentStorage)
	}
	if start > end {
		start = end
	}

	storagePrevPage := page - 1
	if storagePrevPage < 1 {
		storagePrevPage = 1
	}
	storageNextPage := page + 1
	if storageNextPage > totalStoragePages {
		storageNextPage = totalStoragePages
	}

	data := struct {
		Player            *player.Player
		StoragePage       []item.Item
		StoragePageNum    int
		StorageTotalPages int
		StoragePrevPage   int
		StorageNextPage   int
	}{
		Player:            p,
		StoragePage:       p.EquipmentStorage[start:end],
		StoragePageNum:    page,
		StorageTotalPages: totalStoragePages,
		StoragePrevPage:   storagePrevPage,
		StorageNextPage:   storageNextPage,
	}

	templates.ExecuteTemplate(w, "player_detail.html", data)
}

func craftingInventoryHandler(s *store.Store, w http.ResponseWriter, r *http.Request) {
	saveNum, err := strconv.Atoi(r.PathValue("id"))
	if err != nil {
		http.NotFound(w, r)
		return
	}

	p, err := s.GetPlayer(saveNum)
	if err != nil {
		http.Error(w, err.Error(), http.StatusInternalServerError)
		return
	}
	if p == nil {
		http.NotFound(w, r)
		return
	}

	templates.ExecuteTemplate(w, "crafting_inventory.html", p)
}

func main() {
	s, err := store.Open("korusfeed.db")
	if err != nil {
		log.Fatal(err)
	}

	h := hub.NewHub()
	go h.Run()

	pipeline := ingest.NewPipeline(h, s, 4)
	apiHandler := api.NewHandler(pipeline, s, h)

	mux := http.NewServeMux()
	mux.HandleFunc("GET /health", healthHandler)
	mux.HandleFunc("GET /ws", func(w http.ResponseWriter, r *http.Request) {
		hub.ServeWs(h, w, r)
	})
	mux.HandleFunc("GET /", homepageHandler)
	mux.HandleFunc("GET /items", indexHandler)
	mux.HandleFunc("GET /items/html", func(w http.ResponseWriter, r *http.Request) {
		itemListHandler(s, w, r)
	})
	mux.HandleFunc("GET /history/{id}", func(w http.ResponseWriter, r *http.Request) {
		historyHandler(s, w, r)
	})
	mux.HandleFunc("GET /players", playersIndexHandler)
	mux.HandleFunc("GET /players/html", func(w http.ResponseWriter, r *http.Request) {
		playerListHandler(s, w, r)
	})
	mux.HandleFunc("GET /players/{id}", func(w http.ResponseWriter, r *http.Request) {
		playerDetailHandler(s, w, r)
	})
	mux.HandleFunc("GET /players/{id}/crafting", func(w http.ResponseWriter, r *http.Request) {
		craftingInventoryHandler(s, w, r)
	})
	apiHandler.RegisterRoutes(mux)

	log.Println("Korus Feed is listening on :8080")
	if err := http.ListenAndServe(":8080", mux); err != nil {
		log.Fatal(err)
	}
}

func healthHandler(w http.ResponseWriter, r *http.Request) {
	fmt.Fprintln(w, "ok")
}
