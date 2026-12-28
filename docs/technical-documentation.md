**🇬🇧 English** | [🇫🇷 Version française](documentation-technique.md)

# Technical Documentation — Highlights Machine

## 1. Overview

Python pipeline organized as a **`src/` package** with a `main.py` entry point at the root. It downloads YouTube combat sports videos and produces vertical 9:16 highlights enriched with metadata and captions. Target: **macOS Apple Silicon (M4)**, Python **3.14** (`.venv/` virtualenv).

A 4-stage processing chain, orchestrated per video, in "streaming" mode and **resilient** (an isolated failure doesn't stop the batch).

## 2. Package Structure

```
main.py                    Entry point (argparse) → executer_pipeline_complet(url)
src/
├── config.py              Tunable constants + creation of working folders
├── ffmpeg_utils.py        resoudre_ffmpeg(), lancer_ffmpeg()
├── telechargement.py      lister_videos_playlist(), telecharger_video()
├── audio.py               Stage 1 — analyser_audio_fast()
├── vision.py              Stage 2 — verifier_et_cadrer_vision()
├── decoupage.py           Stage 3 — couper_et_recadrer_video()
├── debug_visuel.py        --debug-video mode — split-screen render (annotated 16:9 | final 9:16)
├── enrichissement.py      Stage 4 — enrichir_metadonnees(), naming, captions, manifest
├── historique.py          Registry of already-processed videos (videos_traitees.json)
└── pipeline.py            Orchestration — traiter_video(), executer_pipeline_complet()
```

**Dependency graph**: the stage modules (`audio`, `vision`, `decoupage`, `telechargement`, `enrichissement`) depend only on `config` and `ffmpeg_utils`. `pipeline` depends on all of them. No cycles. Relative imports (`from .config import ...`) → the code runs as a package via `main.py`.

## 3. Data Flow

```
url ──▶ lister_videos_playlist ──▶ [urls]
                                     │  (for each url)
                                     ▼
        telecharger_video ──▶ (chemin_mp4, info)        info = full yt-dlp dict
                                     │
                                     ▼
        analyser_audio_fast ──▶ [(debut, fin), ...]     candidate segments (seconds)
                                     │
                                     ▼
   verifier_et_cadrer_vision ──▶ [{debut, fin, cadrage}, ...]
                                     │
                                     ▼
        enrichir_metadonnees(info) ──▶ meta (dict)       1 LLM call / video
                                     │
              construire_base_nom(meta, id) ──▶ base_nom
                                     ▼
        couper_et_recadrer_video ──▶ [chemins_mp4]
                                     │
             ecrire_legende_txt (per clip) + maj_manifeste
```

## 4. Stage Details

### Stage 1 — Audio Detection (`audio.py`)
1. Extract mono 22 kHz WAV via ffmpeg.
2. Normalization: conversion to **float64 before** squaring (avoids int16² overflow), averaging channels if stereo, dividing by max amplitude (signal scaled to [-1, 1]).
3. **RMS energy per 0.5 s window**, converted to dB.
4. **Adaptive percentile threshold**: `seuil = max(percentile(rms_db, PERCENTILE_PIC), median + MARGE_MIN_DB)`. Key choice — a fixed "median + N dB" threshold fails on compressed broadcast audio (observed dynamic range ~8 dB); the percentile adapts to the actual dynamic range, and the margin floor avoids false positives on uniform sound.
5. Grouping hot windows less than `DUREE_HIGHLIGHT` apart into clusters; the most intense window is kept as the peak.
6. Windowing: **70% pre-roll** (14 s before the peak, 6 s after, for 20 s) — the roar follows the action, so we capture what precedes the peak.
7. Merging overlapping segments. **Output: `[(debut, fin)]` in seconds.**

### Stage 2 — Visual Validation (`vision.py`)
- Model `mlx-community/Qwen3-VL-8B-Instruct-4bit` (Apache 2.0 VLM, commercial use permitted) via **mlx-vlm**, loaded **once** (module cache `_modele_vision`) and reused across all videos; `_liberer_memoire_mlx()` clears the MLX cache after inference. On 16 GB Macs, switch `MODELE_VISION` to `mlx-community/Qwen3-VL-4B-Instruct-4bit`.
- For each segment: frames extracted via **OpenCV** are resized to `VISION_LARGEUR_MAX` (`640` px) before being sent to the VLM (the `0–1000` coordinates being relative, the video's actual resolution is kept for FFmpeg), then cleaned up in a `try/finally` block.
- The model is guided by `PROMPT_DETECTION` to locate only **active fighters** (excluding the referee/coaches/crowd and rejecting non-fight scenes: intro, walkout, interview, decision) and returns a compact JSON `[{"bbox_2d": [x1, y1, x2, y2], "label": "f"}]` in **0–1000** coordinates, parsed by `_parser_boites` (strict JSON with regex fallback).
- `_filtrer_combattants` keeps the ≤2 largest boxes in the usable band (5–95%); `_calculer_cadrage` derives an **adaptive framing**: tight 9:16 crop centered on their midpoint if they fit (or if they are too far apart beyond a cap → readable recentered crop rather than an unreadable zoom-out), otherwise zoom-out + blurred background to show both.
- A segment **with no detection is rejected** (audio false positive or non-fight scene). **Output: `[{debut, fin, cadrage}]`.**
- **Dynamic reframing** (`RECADRAGE_DYNAMIQUE` option): instead of fixed framing, we sample every `INTERVALLE_SUIVI` s, track the fighters' center, **smooth** the trajectory (`_lisser_trajectoire`: moving average + speed limit to prevent jerks), and generate an **`x(t)` expression** (`_construire_expr_pan`, piecewise linear interpolation + even offset) → framing `{"mode":"pan","expr":…}`. Falls back to static framing if the fighters are too far apart (`fit < SEUIL_PAN_FIT`).

### Stage 3 — Cutting & Reframing (`decoupage.py`)
- For each clip: ffmpeg + filter derived from the framing (`_filtre_cadrage`: tight 9:16 crop; widened crop + blurred background via `split`/`gblur`/`overlay`; or **panning** `setpts=PTS-STARTPTS,crop=w:h:'x(t)':0`), re-encoding `libx264 -crf 22` + **`aac 128k`** audio (deliberate audio re-encode: YouTube audio is often `opus`, poorly supported in MP4).
- **Seek by mode**: `pan` uses an **input seek** (`-ss debut -i video -t duree`) so that `t` starts at 0 (essential for the `x(t)` expression); `crop`/`pad` keep the **output trim** (`-i video -ss debut -to fin`), frame-exact.
- Output filename = `{base_nom}_{i}.mp4`, protected against overwriting by `_chemin_unique` (suffix `_2`, `_3`…). **Output: list of produced paths.**
- **Split-screen debug render (`debug_visuel.py`, option `--debug-video` / `DEBUG_VIDEO`)**: at no extra inference cost, `vision.py` attaches the tracking metadata (`t_list`, raw/filtered boxes, `x_list` trajectory) to each clip. If enabled, `generer_videos_debug` assembles in streaming mode via FFmpeg pipe the annotated source video on the left (VLM boxes, darkened out-of-frame area, 9:16 rectangle `pan`/`crop`/`pad`, HUD banner, real-time RMS audio curve) and the final 9:16 clip on the right, with direct copy of the AAC audio track, into `highlights_prets/debug/{base_nom}_{i}_debug.mp4`.

### Stage 4 — Enrichment (`enrichissement.py`)
- **A single LLM call per video** (metadata is at the video level, each clip inherits it).
- `_appeler_ollama`: `POST http://localhost:11434/api/generate` with `format` = **enforced JSON schema**, `stream=False`, `think=False` (disables reasoning for "thinking" models; automatic fallback if the model rejects this field). Default model `mistral:7b`.
- `_extraire_json`: strips any `<think>` block, `json.loads`, fallback to extracting the first balanced brace.
- **Date pitfall neutralized**: `_valider_date` only accepts a plausible `YYYY-MM-DD` date from free text. yt-dlp's `upload_date`/`timestamp` (re-publication date) are **never** used as the event date.
- **Non-blocking**: `enrichir_metadonnees` never raises; any failure (Ollama down, invalid JSON) → fallback `_enrichi=False` with `inconnu` values.
- **Outputs**:
  - `construire_base_nom` → `AAAA-MM-JJ_evenement_vainqueur-vs-perdant_methode` (slugified, ASCII, lowercase; fallback to the YouTube id if not enriched).
  - `ecrire_legende_video` → one `.txt` **per video** (`{base_nom}.txt`, header listing the clips + 4 platforms × {fr, en} + hashtags). Since captions are at the video level, a single file instead of one duplicate per clip.
  - `maj_manifeste` → **`manifeste.json` = source of truth** (upsert deduplicated by `chemin`); **`manifeste.csv` fully regenerated** from the JSON on every write (consistency + dedup guaranteed, even after multiple runs).

## 5. Orchestration & Resilience (`pipeline.py`)

- `executer_pipeline_complet(url_source=None, force=False)`: `url_source` takes precedence, otherwise falls back to `config.URL_SOURCE`. Loops over `lister_videos_playlist` (which returns `(video_id, url)` pairs).
- **Registry of processed videos** (`historique.py`, `videos_traitees.json` file indexed by ID): before downloading, an already-recorded video is **skipped** (`est_deja_traitee`) unless `force=True`. After a `traiter_video` completes (even with 0 clips), the video is recorded (`marquer_traitee`: date + title + nb_clips); **never** on a download failure or crash (→ retry on the next run). Bootstrapped the first time from the `video_id`s in `manifeste.json`.
- Each video is processed in a `try/except/finally`:
  - `except Exception`: clear log, move on to the next video (**batch resilience**).
  - `finally`: delete the source (saves disk space), even on error.
- `traiter_video` short-circuits cleanly if stage 1 or 2 produces nothing.
- In contrast to that tolerance: **`lancer_ffmpeg` fails loudly** (`subprocess.run` + return code check + `RuntimeError` with stderr) — replaces the old silent `os.system`.

## 6. Binaries Outside PATH & YouTube Download (`ffmpeg`, `deno`, `cookies.txt`)

- **`ffmpeg`**: `resoudre_ffmpeg()` locates the binary via `shutil.which`, then Homebrew fallbacks (`/opt/homebrew/bin/ffmpeg`, `/usr/local/bin/ffmpeg`), and raises an explicit error otherwise. Necessary because ffmpeg is often installed outside the venv/pyenv PATH. `telecharger_video` also passes `ffmpeg_location` to yt-dlp (needed for video+audio merging).
- **JS runtime (`deno` / `node`) for `yt-dlp-ejs`**: YouTube requires a supported JavaScript runtime to solve format challenges (`n challenge`). `_options_communes()` in `src/telechargement.py` automatically detects `deno` (recommended, `brew install deno`) and `node` via `_trouver_binaire()` (PATH then `/opt/homebrew/bin`, `/usr/local/bin`) and passes them via the `js_runtimes` option to `yt-dlp` calls (`lister_videos_playlist` and `telecharger_video`). Note: `yt-dlp` rejects older Node versions (e.g. Node 20 marked `unsupported`); prefer `deno`.
- **Cookie authentication (`cookies.txt`)**: if `FICHIER_COOKIES` (`./cookies.txt`, excluded from git via `.gitignore`) exists, `_options_communes()` adds `"cookiefile": FICHIER_COOKIES` to both `yt-dlp` calls. The file must be in Netscape HTTP Cookie File format (generatable via `.venv/bin/yt-dlp --cookies-from-browser <browser> --cookies cookies.txt --skip-download "<URL>"`).

## 7. Dependencies

Declared in `requirements.txt` (tested versions):
- `numpy`, `scipy` (audio), `yt-dlp[default]` (download + `yt-dlp-ejs`, deliberately unpinned because YouTube changes frequently), `opencv-python` (frames), `requests` (Ollama), `streamlit` (web interface).
- `mlx`, `mlx-vlm` with a **platform marker** `sys_platform=="darwin" and platform_machine=="arm64"` (ignored outside Apple Silicon).
- **Outside pip**: `ffmpeg` and `deno` (`brew install ffmpeg deno`), plus the **Ollama** server and an instruct model.
- The vision model `Qwen3-VL-8B-Instruct-4bit` (~5.8 GB, Apache 2.0 license; ~6.2 GB RAM peak on M5 24 GB) is downloaded on the first run by mlx-vlm.

## 8. Design Decisions (Summary)

| Decision | Rationale |
|----------|-----------|
| Adaptive percentile (not a fixed dB threshold) | Robust to the highly variable dynamic range of sources. |
| Metadata at the video level, 1 LLM call | Single-fight videos; avoids N redundant calls. |
| Non-blocking enrichment | An LLM failure must not cause clips to be lost. |
| Vision model loaded once | Loading cost (~3 GB) amortized across the whole batch. |
| JSON as source of truth, CSV regenerated | Dedup and consistency guaranteed between the two formats. |
| ffmpeg resolved explicitly | Independence from the shell PATH. |
| Audio re-encoded to AAC | Platform compatibility (opus-in-MP4 poorly supported). |
| Registry of processed videos | Idempotent daily workflow: don't re-download/re-analyze old videos from the playlist. |

## 9. Extension Points

- **Change the caption model**: `MODELE_LLM` in `config.py` (any instruct Ollama model).
- **Add/remove a platform or language**: `PLATEFORMES` / `LANGUES_LEGENDES` (+ adjust the schema in `_schema_enrichissement` if adding a platform).
- **Replace the visual validation model**: adjust `MODELE_VISION` in `config.py` (any `mlx-vlm`-compatible VLM outputting `bbox_2d`), or rewrite `vision.py` while keeping the signature `verifier_et_cadrer_vision(video_path, candidats) -> [{debut, fin, cadrage}]`. The rest of the pipeline is unchanged.
- **Target another sport / content type**: adjust `PROMPT_DETECTION` (grounding) and the enrichment prompt (`_construire_prompt_enrichissement`).

## 10. Verification

No automated test suite in the repo. Manual checks available:
```bash
python3 -m py_compile src/*.py main.py            # syntax of all modules
.venv/bin/python -c "from src.pipeline import executer_pipeline_complet"   # import wiring
.venv/bin/python main.py "https://www.youtube.com/watch?v=..."             # real run on a video
```
The pipeline was validated end-to-end on a real case (UFC 239, Masvidal–Askren): audio detection → 2 moments, visual validation → 2/2, 404×720 clips rendered, bilingual captions and manifest generated.
