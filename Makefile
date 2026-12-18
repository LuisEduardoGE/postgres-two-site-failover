PYTHON ?= python

.DEFAULT_GOAL := help
.PHONY: help install demo-two demo-three demo-link test lint clean

help: ## List available targets
	@grep -E '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  %-12s %s\n", $$1, $$2}'

install: ## Install the test and lint tools (the lab itself needs none)
	$(PYTHON) -m pip install -r requirements-dev.txt

demo-two: ## Two sites, flood site 1: the replica refuses to take over
	$(PYTHON) lab.py demo two-sites

demo-three: ## Three sites, same flood: the replica takes over
	$(PYTHON) lab.py demo three-sites

demo-link: ## Two sites, cut the link: a healthy primary steps down
	$(PYTHON) lab.py demo link-cut

test: ## Run every test, three clusters at a time
	$(PYTHON) -m pytest -q -n 3 --dist worksteal

lint: ## Lint and check formatting
	$(PYTHON) -m ruff check .
	$(PYTHON) -m ruff format --check .

clean: ## Remove the lab's containers, networks and caches
	$(PYTHON) lab.py down two-sites
	$(PYTHON) lab.py down three-sites
	rm -rf .pytest_cache .ruff_cache
