**🇬🇧 English** | [🇫🇷 Version française](README.fr.md)

# Local MMA Highlights Pipeline (100% On-Device on Apple Silicon)

An end-to-end multimodal pipeline that turns full combat sports videos (UFC / MMA / boxing) into **publish-ready vertical `9:16` highlight clips**, complete with structured fight metadata, bilingual captions (EN/FR), and a CSV/JSON publishing manifest — **running 100% locally on Apple Silicon with $0 cloud API spend**.

> 📝 **Full engineering write-up**: [Building a 100% Local MMA Highlights Pipeline on Apple Silicon (and the 4 Real Problems I Hit)](https://dev.to/rubs019/building-a-100-local-mma-highlights-pipeline-on-apple-silicon-and-the-4-real-problems-i-hit-34c4)

![Split-screen --debug-video demo: annotated 16:9 analysis on the left and final 9:16 vertical clip on the right](docs/assets/preview_8s.jpg)

## 4-Stage Architecture

1. **Adaptive Audio Peak Detection (CPU)** — detects high-energy crowd/commentary moments using an adaptive 98th-percentile RMS threshold (`max(p98, median + 4 dB)`) with an asymmetric pre-roll (70% before / 30% after the audio peak).
2. **Visual Validation & Fighter Grounding (MLX — `Qwen3-VL-8B-Instruct-4bit`, Apache 2.0)** — filters out non-fight segments (walkouts, interviews, decisions) and localizes active fighters while ignoring the referee (~2.7 s/frame at `640×360`, ~6 GB peak RAM on Apple M5).
3. **Adaptive `9:16` Framing & Rendering (FFmpeg)** — automatically picks between a tight `9:16` crop, zoom-out with blurred background (`gblur`), or smoothed horizontal panning (`x(t)`), plus an optional `--debug-video` split-screen overlay.
4. **Metadata & Caption Enrichment (Local Ollama LLM)** — extracts fight metadata and generates bilingual EN/FR captions alongside `manifeste.csv` / `.json`.

## Local Vision Benchmark (Apple M5, 24 GB Unified RAM)

Evaluated on 12 key frames from *Dustin Poirier vs Benoît Saint Denis* (intro, stand-up, clinch, ground grappling, KO, final decision):

| Metric | `LocateAnything-3B-4bit` | `Qwen3-VL-4B-Instruct-4bit` | `Qwen3-VL-8B-Instruct-4bit` |
| :--- | :---: | :---: | :---: |
| **License** | NVIDIA Non-Commercial | Apache 2.0 | **Apache 2.0** |
| **Peak MLX RAM** | 6.42 GB | 3.85 GB | **6.02 GB** *(640px)* |
| **Valid Strict JSON** | 12 / 12 | 9 / 12 *(3 broken JSONs)* | **12 / 12 (100%)** |
| **Non-Fight Rejection** *(intro + decision)* | 0 / 4 | 0 / 4 | **4 / 4 (100%)** |
| **Active Fight Detection** | 8 / 8 | 6 / 8 | **8 / 8 (100%)** |

<details>
<summary>View 3-column visual comparison sheets (LocateAnything-3B | Qwen3-VL-4B | Qwen3-VL-8B)</summary>

![Vision benchmark part 1](docs/assets/comparaison_part1.jpg)
![Vision benchmark part 2](docs/assets/comparaison_part2.jpg)

</details>

## Quick Start

```bash
# Prerequisites: Apple Silicon Mac, ffmpeg and deno (brew install ffmpeg deno), local Ollama server running
make install   # or: .venv/bin/pip install -r requirements.txt

# If YouTube asks for authentication ("Sign in to confirm you're not a bot"),
# export your browser cookies once into cookies.txt (gitignored):
.venv/bin/yt-dlp --cookies-from-browser brave --cookies cookies.txt --skip-download "https://www.youtube.com/watch?v=..."

# Run on a video or playlist
.venv/bin/python main.py "https://www.youtube.com/watch?v=..."
.venv/bin/python main.py "https://www.youtube.com/watch?v=..." --debug-video  # also renders the split-screen debug demo

# Local web UI (Streamlit): run jobs, browse clips, captions, and manifest
make web       # or: .venv/bin/streamlit run interface_web.py
```

Generated clips, `.txt` captions, and the publishing manifest (`manifeste.csv` / `.json`) are written to `highlights_prets/`.

## Documentation

- 📘 **[Functional Documentation (FR)](docs/documentation-fonctionnelle.md)** — pipeline behavior, outputs, configuration, and current limits.
- 🔧 **[Technical Documentation (FR)](docs/documentation-technique.md)** — architecture, algorithms, design decisions, and extension points.

## Repository Layout

```text
main.py            CLI entry point (source URL, --debug-video, --force)
interface_web.py   Local Streamlit web interface
Makefile           Shortcuts for install / run / web / check / clean
src/               Core package: config, ffmpeg_utils, telechargement, audio,
                   vision, decoupage, debug_visuel, enrichissement, pipeline
docs/              Documentation and visual benchmark assets
requirements.txt   Pinned Python dependencies
```

## License

This repository is licensed under the **Apache License 2.0** (see [LICENSE](LICENSE)).  
The visual validation model **Qwen3-VL-8B-Instruct-4bit** (`mlx-community/Qwen3-VL-8B-Instruct-4bit`) is also **Apache 2.0** (commercial use permitted). Please ensure you hold the appropriate rights to any source video footage processed for commercial use.
