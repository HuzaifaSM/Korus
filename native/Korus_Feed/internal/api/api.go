package api

import (
	"encoding/json"
	"fmt"
	"log"
	"net/http"
	"strconv"

	"korusfeed/internal/hub"
	"korusfeed/internal/ingest"
	"korusfeed/internal/item"
	"korusfeed/internal/player"
	"korusfeed/internal/store"
)

type Handler struct {
	pipeline *ingest.Pipeline
	store    *store.Store
	hub      *hub.Hub
}

func NewHandler(p *ingest.Pipeline, s *store.Store, h *hub.Hub) *Handler {
	return &Handler{pipeline: p, store: s, hub: h}
}

func (h *Handler) RegisterRoutes(mux *http.ServeMux) {
	mux.HandleFunc("GET /api/items", h.searchItems)
	mux.HandleFunc("POST /api/items", h.submitItem)
	mux.HandleFunc("GET /api/items/{id}", h.itemDetail)
	mux.HandleFunc("GET /api/items/{id}/history", h.itemHistory)

	mux.HandleFunc("GET /api/players", h.searchPlayers)
	mux.HandleFunc("POST /api/players", h.submitPlayer)
	mux.HandleFunc("GET /api/players/{id}", h.playerDetail)
}

func (h *Handler) submitItem(w http.ResponseWriter, r *http.Request) {
	var sub struct {
		item.Item
		Event string `json:"event"`
	}
	if err := json.NewDecoder(r.Body).Decode(&sub); err != nil {
		http.Error(w, err.Error(), http.StatusBadRequest)
		return
	}

	event := sub.Event
	if event == "" {
		event = "Created"
	}

	h.pipeline.Submit(sub.Item, event)
	fmt.Fprintln(w, "accepted")
}

func (h *Handler) searchItems(w http.ResponseWriter, r *http.Request) {
	page, _ := strconv.Atoi(r.URL.Query().Get("page"))
	f := store.Filter{
		Name:        r.URL.Query().Get("name"),
		Player:      r.URL.Query().Get("player"),
		Rarity:      r.URL.Query().Get("rarity"),
		Slot:        r.URL.Query().Get("slot"),
		Stat:        r.URL.Query().Get("stat"),
		MinDamage:   r.URL.Query().Get("min_damage"),
		MinDefense:  r.URL.Query().Get("min_defense"),
		Level:       r.URL.Query().Get("level"),
		LevelMode:   r.URL.Query().Get("level_mode"),
		DefenseType: r.URL.Query().Get("defense_type"),
		BaseType:    r.URL.Query().Get("base_type"),
		SortBy:      r.URL.Query().Get("sort_by"),
		SortDir:     r.URL.Query().Get("sort_dir"),
		Page:        page,
	}

	items, _, err := h.store.Search(f)
	if err != nil {
		http.Error(w, err.Error(), http.StatusInternalServerError)
		return
	}

	w.Header().Set("Content-Type", "application/json")
	json.NewEncoder(w).Encode(items)
}

func (h *Handler) itemDetail(w http.ResponseWriter, r *http.Request) {
	id := r.PathValue("id")

	it, err := h.store.Get(id)
	if err != nil {
		http.Error(w, err.Error(), http.StatusInternalServerError)
		return
	}
	if it == nil {
		http.NotFound(w, r)
		return
	}

	w.Header().Set("Content-Type", "application/json")
	json.NewEncoder(w).Encode(it)
}

func (h *Handler) itemHistory(w http.ResponseWriter, r *http.Request) {
	id := r.PathValue("id")

	history, err := h.store.GetHistory(id)
	if err != nil {
		http.Error(w, err.Error(), http.StatusInternalServerError)
		return
	}

	w.Header().Set("Content-Type", "application/json")
	json.NewEncoder(w).Encode(history)
}

func (h *Handler) submitPlayer(w http.ResponseWriter, r *http.Request) {
	var p player.Player
	if err := json.NewDecoder(r.Body).Decode(&p); err != nil {
		log.Printf("submitPlayer: decode failed: %v", err)
		http.Error(w, err.Error(), http.StatusBadRequest)
		return
	}

	if p.Name == "" {
		log.Printf("submitPlayer: rejected save %d: missing name", p.SaveNum)
		http.Error(w, "player missing name", http.StatusBadRequest)
		return
	}

	if err := h.store.SavePlayer(p); err != nil {
		log.Printf("submitPlayer: save failed for save %d: %v", p.SaveNum, err)
		http.Error(w, err.Error(), http.StatusInternalServerError)
		return
	}

	log.Printf("submitPlayer: saved player %q (save %d)", p.Name, p.SaveNum)

	if data, err := json.Marshal(p); err == nil {
		h.hub.Broadcast(data)
	}

	fmt.Fprintln(w, "accepted")
}

func (h *Handler) searchPlayers(w http.ResponseWriter, r *http.Request) {
	page, _ := strconv.Atoi(r.URL.Query().Get("page"))
	f := store.PlayerFilter{
		Name:       r.URL.Query().Get("name"),
		ClassName:  r.URL.Query().Get("class_name"),
		Ascendancy: r.URL.Query().Get("ascendancy"),
		Page:       page,
	}

	summaries, _, err := h.store.SearchPlayers(f)
	if err != nil {
		http.Error(w, err.Error(), http.StatusInternalServerError)
		return
	}

	w.Header().Set("Content-Type", "application/json")
	json.NewEncoder(w).Encode(summaries)
}

func (h *Handler) playerDetail(w http.ResponseWriter, r *http.Request) {
	saveNum, err := strconv.Atoi(r.PathValue("id"))
	if err != nil {
		http.Error(w, "invalid save number", http.StatusBadRequest)
		return
	}

	p, err := h.store.GetPlayer(saveNum)
	if err != nil {
		http.Error(w, err.Error(), http.StatusInternalServerError)
		return
	}
	if p == nil {
		http.NotFound(w, r)
		return
	}

	w.Header().Set("Content-Type", "application/json")
	json.NewEncoder(w).Encode(p)
}
