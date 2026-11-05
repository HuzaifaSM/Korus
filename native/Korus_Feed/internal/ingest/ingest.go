package ingest

import (
	"encoding/json"
	"fmt"
	"log"

	"korusfeed/internal/hub"
	"korusfeed/internal/item"
	"korusfeed/internal/store"
)

type Submission struct {
	item  item.Item
	event string
}

type Pipeline struct {
	jobs  chan Submission
	hub   *hub.Hub
	store *store.Store
}

func NewPipeline(h *hub.Hub, s *store.Store, workers int) *Pipeline {
	p := &Pipeline{
		jobs:  make(chan Submission, 100),
		hub:   h,
		store: s,
	}

	for i := 0; i < workers; i++ {
		go p.worker(i)
	}

	return p
}

func (p *Pipeline) Submit(it item.Item, event string) {
	p.jobs <- Submission{item: it, event: event}
}

func (p *Pipeline) worker(id int) {
	for job := range p.jobs {
		it := job.item

		if err := validate(it); err != nil {
			log.Printf("worker %d: rejected item %s: %v", id, it.ID, err)
			continue
		}

		if err := p.store.Save(it); err != nil {
			log.Printf("worker %d: save failed for item %s: %v", id, it.ID, err)
			continue
		}

		if err := p.store.SaveSnapshot(it.ID, job.event, it); err != nil {
			log.Printf("worker %d: snapshot failed for item %s: %v", id, it.ID, err)
		}

		data, err := json.Marshal(it)
		if err != nil {
			log.Printf("worker %d: marshal error: %v", id, err)
			continue
		}

		p.hub.Broadcast(data)
		log.Printf("worker %d: broadcasted item %s", id, it.ID)
	}
}

func validate(it item.Item) error {
	if it.ID == "" {
		return fmt.Errorf("item missing id")
	}
	if it.Name == "" {
		return fmt.Errorf("item %q missing name", it.ID)
	}
	return nil
}
