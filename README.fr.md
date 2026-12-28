[🇬🇧 English version](README.md) | **🇫🇷 Français**

# Machine à highlights MMA (100 % IA locale sur Apple Silicon)

Pipeline multimodal qui transforme automatiquement un combat complet (UFC / MMA / boxe) en **clips verticaux 9:16 prêts à publier**, avec métadonnées structurées, légendes bilingues (FR/EN) et manifeste CSV/JSON — **100 % en local sur Apple Silicon, 0 € de coût API cloud**.

> 📝 **Article technique complet (EN)** : [Building a 100% Local MMA Highlights Pipeline on Apple Silicon (and the 4 Real Problems I Hit)](https://dev.to/rubs019/building-a-100-local-mma-highlights-pipeline-on-apple-silicon-and-the-4-real-problems-i-hit-34c4)

![Démo split-screen --debug-video : analyse 16:9 annotée à gauche et rendu 9:16 final à droite](docs/assets/preview_8s.jpg)

## Architecture en 4 étapes

1. **Détection audio adaptative (CPU)** — repère les pics d’intensité RMS au 98ᵉ percentile (`max(p98, médiane + 4 dB)`) avec pré-roll asymétrique (70 % avant / 30 % après le pic).
2. **Validation visuelle & localisation (MLX — `Qwen3-VL-8B-Instruct-4bit`, Apache 2.0)** — rejette les scènes hors combat (intros, interviews, décisions) et localise les combattants en ignorant l’arbitre (~2,7 s/frame en `640×360`, pic RAM ~6 Go sur Mac M5).
3. **Découpage & recadrage 9:16 (FFmpeg)** — choisit automatiquement entre crop serré, zoom arrière + fond flou (`gblur`) ou panoramique lissé (`x(t)`), avec un mode `--debug-video` split-screen annoté.
4. **Enrichissement (LLM local Ollama)** — extrait les métadonnées du combat et génère légendes FR/EN + manifeste (`manifeste.csv` / `.json`).

## Benchmark vision local (Apple M5, 24 Go RAM)

Évalué sur 12 frames clés de *Dustin Poirier vs Benoît Saint Denis* (intro, debout, clinch, grappling au sol, KO, décision finale) :

| Métrique | `LocateAnything-3B-4bit` | `Qwen3-VL-4B-Instruct-4bit` | `Qwen3-VL-8B-Instruct-4bit` |
| :--- | :---: | :---: | :---: |
| **Licence** | NVIDIA non-commerciale | Apache 2.0 | **Apache 2.0** |
| **Pic RAM MLX** | 6,42 Go | 3,85 Go | **6,02 Go** *(640px)* |
| **Sorties JSON valides** | 12 / 12 | 9 / 12 *(3 JSON cassés)* | **12 / 12 (100 %)** |
| **Rejet hors combat** *(intro + décision)* | 0 / 4 | 0 / 4 | **4 / 4 (100 %)** |
| **Détection en combat actif** | 8 / 8 | 6 / 8 | **8 / 8 (100 %)** |

<details>
<summary>Voir les planches comparatives 3 colonnes (LocateAnything-3B | Qwen3-VL-4B | Qwen3-VL-8B)</summary>

![Benchmark vision partie 1](docs/assets/comparaison_part1.jpg)
![Benchmark vision partie 2](docs/assets/comparaison_part2.jpg)

</details>

## Démarrage rapide

```bash
# Prérequis : Mac Apple Silicon, ffmpeg et deno (brew install ffmpeg deno), serveur Ollama lancé
make install   # ou : .venv/bin/pip install -r requirements.txt

# Si YouTube demande une authentification ("Sign in to confirm you're not a bot"),
# exporter une fois vos cookies navigateur dans cookies.txt (ignoré par git) :
.venv/bin/yt-dlp --cookies-from-browser brave --cookies cookies.txt --skip-download "https://www.youtube.com/watch?v=..."

# Lancer sur une vidéo ou une playlist
.venv/bin/python main.py "https://www.youtube.com/watch?v=..."
.venv/bin/python main.py "https://www.youtube.com/watch?v=..." --debug-video  # génère aussi la démo split-screen

# Interface web locale (Streamlit) : lancer un traitement, parcourir clips et légendes
make web       # ou : .venv/bin/streamlit run interface_web.py
```

Les clips, légendes `.txt` et le manifeste (`manifeste.csv` / `.json`) arrivent dans `highlights_prets/`.

## Documentation

- 📘 **[Documentation fonctionnelle](docs/documentation-fonctionnelle.md)** — ce que fait le pipeline, ce qu’on obtient, réglages et limites.
- 🔧 **[Documentation technique](docs/documentation-technique.md)** — architecture, algorithmes, décisions de conception et points d’extension.

## Structure

```text
main.py            Point d'entrée CLI (URL en argument, --debug-video, --force)
interface_web.py   Interface web locale (Streamlit)
Makefile           Raccourcis install / run / web / check / clean
src/               Package : config, ffmpeg_utils, telechargement, audio,
                   vision, decoupage, debug_visuel, enrichissement, pipeline
docs/              Documentation fonctionnelle, technique et assets visuels
requirements.txt   Dépendances Python épinglées
```

## Licence

Code distribué sous licence **Apache 2.0** (voir [LICENSE](LICENSE)).  
Le modèle de validation visuelle **Qwen3-VL-8B-Instruct-4bit** (`mlx-community/Qwen3-VL-8B-Instruct-4bit`) est également sous **Apache 2.0** (usage commercial autorisé). Attention toutefois aux **droits d’auteur des vidéos sources** : en usage commercial, n’utilisez que des vidéos dont vous détenez les droits.
