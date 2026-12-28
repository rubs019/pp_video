**🇬🇧 English** | [🇫🇷 Version française](documentation-fonctionnelle.md)

# Functional Documentation — Highlights Machine

## 1. Purpose

Automatically turn combat sports videos (UFC / MMA / boxing) published on YouTube into **short vertical clips (9:16 format)** ready to post on social media, **along with everything you need to publish them**: a readable title, bilingual captions, hashtags, and a tracking spreadsheet.

The pipeline delivers a complete chain: "I give it a playlist (or a video) → I get ready-to-post excerpts, properly identified and captioned."

## 2. What the Pipeline Does, Step by Step (Business View)

For each video processed:

1. **Download** — the video is fetched from YouTube (quality capped at 720p for speed).
2. **Highlight detection (audio)** — the pipeline "listens" to the soundtrack and spots peaks in audio intensity (a crowd erupting, a KO). These are the highlight candidates.
3. **Visual validation (visual AI)** — each detected moment is visually confirmed: it checks that fighters are actually in frame and **automatically recenters** the vertical framing on the action. An audio spike with no visible action is discarded (avoids false positives).
4. **Cutting & reframing** — validated segments are cut and reframed to vertical 9:16.
5. **Enrichment (local text AI)** — the pipeline reads the video's title/description and derives the metadata (fighters, event, fight date, weight class, result), then **writes ready-to-publish captions**.

So a "blind" input video comes out as **several identified, framed, and captioned clips**.

## 3. What You Get as Output

Everything lands in the `highlights_prets/` folder. For each clip:

| Output | Description |
|--------|-------------|
| **The video clip** | Vertical 9:16 MP4, ~20 s, with a readable filename. E.g.: `2019-07-06_ufc-239_masvidal-vs-askren_ko_0.mp4` |
| **One `.txt` caption file per video** | Named after the video (`{base_nom}.txt`), it covers **all its clips** and lists their filenames. For **4 platforms** (Instagram Reels, TikTok, YouTube Shorts, X) and in **French + English**, it contains a catchy text and hashtags — ready to copy and paste. |
| **The manifest** (`manifeste.csv` and `manifeste.json`) | A **summary table of all clips** produced: file, fighters, winner/loser, event, fight date, weight class, win method, caption path. |

### Concrete Example (real test)
Input: a "Jorge Masvidal vs Ben Askren — UFC 239" video.
Output: 2 clips (`..._0.mp4`, `..._1.mp4`), each with its bilingual `.txt` caption, and one row per clip in the manifest with: fighters = *Jorge Masvidal, Ben Askren*, winner = *Masvidal*, event = *UFC 239*, **date_combat = 2019-07-06**, weight = *Welterweight*, method = *KO*.

### The Manifest: Your Planning Tool
`manifeste.csv` opens in any spreadsheet app. That's where you **plan your posts**: one row = one clip, with all the info needed to choose what to post, when, on which platform, and with which caption. It is **cumulative** (each new video adds its rows) and **deduplicated**.

## 4. How to Run

The URL is passed **directly at launch** (no need to edit any file):

```bash
# A whole playlist
.venv/bin/python main.py "https://www.youtube.com/playlist?list=YOUR_PLAYLIST"

# A single video
.venv/bin/python main.py "https://www.youtube.com/watch?v=YOUR_VIDEO"

# Reprocess everything, ignoring the registry of already-processed videos
.venv/bin/python main.py "https://www.youtube.com/playlist?list=..." --force

# Also generate a split-screen demo video (annotated 16:9 | final 9:16) in highlights_prets/debug/
.venv/bin/python main.py "https://www.youtube.com/watch?v=YOUR_VIDEO" --debug-video
```

**Web interface (Streamlit)** — to launch processing and browse results without the command line:
```bash
.venv/bin/streamlit run interface_web.py
```
Three tabs: **Lancer** (URL + reprocessing option, live logs), **Galerie** (clip playback + FR/EN captions to copy), **Manifeste & registre** (tables, CSV download, already-processed videos).

The pipeline processes videos **one at a time** ("streaming" mode): download → process → delete the source to save disk space → next video.

### Daily Runs: Already-Processed Videos Are Skipped

The pipeline keeps a **registry** (`highlights_prets/videos_traitees.json`) of already-processed videos. On each run, it **automatically skips** the ones it has already analyzed, **even before downloading them**. You can therefore **re-run the same playlist every day** without reprocessing existing content: only new videos are processed.

- A video is recorded as soon as it has been **analyzed all the way through**, even if it produced no clips.
- The registry file is human-readable (ID, processing date, title, number of clips) — it's your record of "what has already been done".
- To **force reprocessing** despite the registry: add `--force`.

## 5. What You Can Adjust (in `src/config.py`)

| Setting | Effect |
|---------|--------|
| `DUREE_HIGHLIGHT` | Target clip duration (default 30 s). |
| `RECADRAGE_DYNAMIQUE` | `True` = the frame **follows the action** (smooth panning); `False` (default) = fixed framing, faster. |
| `PERCENTILE_PIC` / `MARGE_MIN_DB` | Audio detection sensitivity (the higher the percentile, the fewer moments are kept). |
| `PLATEFORMES` | List of platforms to generate captions for. |
| `LANGUES_LEGENDES` | Caption languages (default: French + English). |
| `MODELE_VISION` | VLM model (MLX) for visual validation (`Qwen3-VL-8B-Instruct-4bit` by default, or `4B-Instruct-4bit` on 16 GB Macs). |
| `VISION_LARGEUR_MAX` | Max width of frames sent to the VLM (default `640` px) to speed up inference without losing framing accuracy. |
| `MODELE_LLM` | Ollama model used for captions. A lighter model (e.g. `mistral:7b`) = faster. |
| `FICHIER_COOKIES` | Path to the `cookies.txt` file (default `./cookies.txt`), used automatically by `yt-dlp` if it exists. |
| `DEBUG_VIDEO` | `True` = always generate the split-screen debug videos (otherwise toggleable case by case via `--debug-video`). |

## 6. Known Limitations and Expected Behavior

- **No clip produced** if: the soundtrack has no standout peak, or the visual AI detects nobody in the detected moments. This is intentional (we don't publish emptiness).
- **Single-fight videos**: the pipeline assumes one video = one fight. All clips from the same video inherit the same metadata. A multi-fight compilation would not be segmented correctly per fight.
- **Captions unavailable**: if the local text service (Ollama) isn't running, the clips are **still produced** (named with the YouTube ID), but without enriched captions. The pipeline never stops because of this.
- **A failure on one video doesn't stop the batch**: the faulty video is reported and processing moves on to the next one.

## 7. Prerequisites (Environment)

- **Apple Silicon Mac (M4)** — the visual validation step relies on an Apple Silicon–optimized model.
- **ffmpeg** and **Deno** installed (`brew install ffmpeg deno`). Deno serves as the JavaScript runtime for `yt-dlp` to decode YouTube video formats.
- **Ollama** running locally with an instruct model, for captions.
- Python dependencies: `pip install -r requirements.txt` (use `pip install -U -r requirements.txt` to keep `yt-dlp[default]` up to date).

### YouTube Authentication (`cookies.txt`)

On some videos, YouTube blocks anonymous requests (*"Sign in to confirm you're not a bot"*). The pipeline automatically detects a Netscape-format `cookies.txt` file at the project root (gitignored).

To generate it from your logged-in browser (replace `brave` with `chrome`, `firefox`, or `safari` as appropriate):

```bash
.venv/bin/yt-dlp --cookies-from-browser brave --cookies cookies.txt --skip-download "https://www.youtube.com/watch?v=..."
```

Alternatively, you can export your cookies in Netscape format using a dedicated extension (e.g. *Get cookies.txt LOCALLY*) and save the file as `./cookies.txt`.

## 8. Legal Notes — Model License & Video Rights

- **AI models**: the visual validation model (**Qwen3-VL-8B-Instruct-4bit**) is under the **Apache 2.0 license** (commercial use permitted).
- **Rights to source videos**: for any commercial use (client work, monetized distribution), make sure you only process videos for which you or your client hold the exploitation rights.
