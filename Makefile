# Makefile — pipeline de highlights verticaux (Apple Silicon M4)
#
# Raccourcis des commandes de base du projet. Cible par défaut : `help`.
#
# Exemples :
#   make install                 # crée .venv (python3.14) + installe requirements.txt
#   make run URL="https://www.youtube.com/playlist?list=..."
#   make run                     # sans URL : utilise URL_SOURCE de src/config.py
#   make run-force URL="..."     # retraite même les vidéos déjà au registre
#   make web                     # interface Streamlit locale
#   make check                   # vérifie la syntaxe de tous les modules
#   make clean                   # supprime les caches Python (__pycache__, *.pyc)

# --- Variables ---------------------------------------------------------------
VENV      := .venv
PYTHON    := $(VENV)/bin/python
STREAMLIT := $(VENV)/bin/streamlit
BOOTSTRAP := python3.14          # interpréteur système utilisé pour créer le venv
URL       ?=                     # passée en argument : make run URL="..."

.DEFAULT_GOAL := help
.PHONY: help install run run-force web check clean

# --- Cibles ------------------------------------------------------------------
help: ## Affiche cette aide
	@printf "\nPipeline de highlights — cibles disponibles :\n\n"
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) \
		| awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-12s\033[0m %s\n", $$1, $$2}'
	@printf "\nAstuce : passez l'URL avec  make run URL=\"https://...\"\n\n"

install: ## Crée .venv (python3.14) si absent, puis installe requirements.txt
	@test -d $(VENV) || { echo ">> Création du venv avec $(BOOTSTRAP)"; $(BOOTSTRAP) -m venv $(VENV); }
	$(PYTHON) -m pip install --upgrade pip
	$(PYTHON) -m pip install -r requirements.txt
	@printf "\n>> Rappel : ffmpeg (brew install ffmpeg) et Ollama (serveur local + modèle instruct) restent à installer hors pip.\n"

run: ## Lance le pipeline (URL="..." optionnelle, sinon URL_SOURCE de config.py)
	$(PYTHON) main.py $(if $(strip $(URL)),"$(URL)")

run-force: ## Comme run, mais retraite les vidéos déjà enregistrées (--force)
	$(PYTHON) main.py $(if $(strip $(URL)),"$(URL)") --force

web: ## Lance l'interface web locale (Streamlit)
	$(STREAMLIT) run interface_web.py

check: ## Vérifie la syntaxe de tous les modules (py_compile)
	$(PYTHON) -m py_compile src/*.py main.py interface_web.py
	@echo ">> Syntaxe OK."

clean: ## Supprime les caches Python (__pycache__, *.pyc) — ne touche pas aux données
	find . -type d -name __pycache__ -prune -exec rm -rf {} +
	find . -type f -name '*.pyc' -delete
	@echo ">> Caches Python supprimés."