# Setup Status & Development Log

## ✅ Current Status: Production Ready

All components installed, tested, and optimized. YouTube downloads verified with **Deno + `yt-dlp[default]`** (bundled **`yt-dlp-ejs`**). Full **17-video** batch completed successfully (April 26, 2026).

---

## Environment

- **Hardware:** MacBook Air M1
- **OS:** macOS darwin 24.6.0
- **Python:** 3.12.12 (via pyenv)
- **Package Manager:** uv
- **Last Updated:** April 26, 2026

---

## Installed Components

### Prerequisites
| Tool | Version | Status |
|------|---------|--------|
| uv | latest | ✅ e.g. `~/.local/bin/uv` |
| ffmpeg | latest | ✅ Homebrew (`/opt/homebrew/bin/ffmpeg`) |
| Deno | 2.0+ (e.g. 2.7.x) | ✅ Required for yt-dlp EJS / YouTube n-challenges ([EJS wiki](https://github.com/yt-dlp/yt-dlp/wiki/EJS)) |
| Ollama | latest | ✅ e.g. `/usr/local/bin/ollama` (app must be running for rewrites) |

### Python Dependencies
| Package | Version | Role |
|---------|---------|------|
| yt-dlp[default] | 2026.3.17 | YouTube download; **`default`** extra pulls **`yt-dlp-ejs`** solvers |
| yt-dlp-ejs | (pinned via lock) | EJS challenge scripts used by yt-dlp + Deno |
| faster-whisper | 1.2.x | CPU speech-to-text (`language=None`, auto-detect) |
| ollama | 0.6.x | Ollama Python client |
| ffmpeg-python | 0.2.x | FFmpeg wrapper |

**Removed from `pyproject.toml` (no longer used by `app.py`):** `torch`, `openai-whisper` — shrinks install; GPU Whisper experiment fully reverted (see `M1_GPU_FINDINGS.md`).

### Ollama Models
| Model | Size | Status | Used For |
|-------|------|--------|----------|
| qwen2.5:7b-instruct | ~4.7GB | ✅ **Active** | Script rewriting (current) |
| gemma4:e4b | 8.9GB | ✅ Available | Previous model (replaced) |
| llama3:latest | ~4GB | ✅ Available | Backup |
| llama3.2:latest | ~2GB | ✅ Available | Backup |

---

## Development History

### Phase 1 — Initial Setup
- Created `app.py` with core workflow (yt-dlp → faster-whisper → ollama)
- Set up `pyproject.toml` with uv for dependency management
- Configured CPU-only Whisper (`device="cpu"`, `compute_type="int8"`)
- Early builds locked transcription to Chinese (`language="zh"`); **current code uses `language=None`** (auto-detect, language-preserving end-to-end)
- Implemented error handling with `failed_urls.txt` logging
- **Model:** llama3

### Phase 2 — Upgraded to Gemma 4 E4B
- Switched from `llama3` to `gemma4:e4b` (better reasoning, M1-optimized)
- Verified model via Ollama HTTP API (CLI had crash issues on this machine)
- Tested with real video: `https://www.youtube.com/watch?v=kEo-3Gndev4`
- **Result:** ✅ 57-line HK Cantonese script, ~8 min processing

### Phase 3 — M1 GPU Experiment (Reverted)
- Added `openai-whisper` + PyTorch MPS for GPU transcription
- Implemented GPU + CPU fallback architecture (`_transcribe_with_fallback`)
- **Finding:** GPU (openai-whisper MPS) produced shorter/less accurate transcripts vs CPU (faster-whisper)
- **Decision:** Reverted transcription to CPU-only for quality
- GPU findings documented in `M1_GPU_FINDINGS.md`

### Phase 4 — Multi-threading
- Added `ThreadPoolExecutor` for parallel video downloads (max 3 workers)
- Added `threading.Semaphore` to serialize transcription (memory safety)
- Added `threading.Semaphore` to serialize Ollama calls (9GB model protection)
- Added `threading.Lock` for thread-safe `failed_urls.txt` logging
- Unique temp audio filenames per thread (`temp_audio_{tmp_id}.m4a`)
- Video-ID prefixed console logs for easy tracking
- **Result:** ✅ Parallel downloads + stable quality + M1 memory safe

### Phase 5 — Prompt & Model Fixes
- **Problem:** `gemma4:e4b` consistently ignored rewriting instructions, producing structured summaries/analyses with markdown instead of voiceover scripts, regardless of prompt wording.
- **Root cause diagnosis:** Raw transcript confirmed high quality (~18K chars for 20-min video). Issue was entirely model behaviour — `gemma4:e4b` at that quantization level could not reliably follow Chinese-language rewriting instructions.
- **Fixes applied:**
  1. **Switched LLM** from `gemma4:e4b` → `qwen2.5:7b-instruct` — purpose-built for Chinese, significantly better instruction following
  2. **Fixed chunking** — previous `chunk_text()` only split at `。！？\n`; Cantonese speech transcripts have few such characters, so the entire 18K+ char transcript was sent as one chunk. Fixed to split every ~1200 chars at nearest punctuation, falling back to hard split
  3. **Added summarization fallback** — if any chunk output is < 40% of input length, the raw chunk is used directly
  4. **Switched to `ollama.chat()`** — more reliable instruction following than `ollama.generate()`
  5. **Set `temperature=0`** — eliminates model creativity drift; enforces strict instruction following
  6. **Updated system prompt** — language-agnostic ("rewrite in the SAME language as input, do NOT translate")
- **Result:** ✅ Full-length voiceover scripts, no summaries, no markdown, correct language preserved

### Phase 6 — YouTube EJS, deps, docs, batch hardening (April 2026)
- **Problem:** PyPI `yt-dlp` alone could not fetch real audio formats (“Requested format is not available” / storyboards only) without a JS runtime and EJS solver scripts; cookies + web path also hit n-challenge failures.
- **Fixes:**
  1. **`yt-dlp[default]`** in `pyproject.toml` — installs **`yt-dlp-ejs`** on `uv sync` (no `remote_components` needed for typical use)
  2. **Deno** on PATH — [yt-dlp EJS wiki](https://github.com/yt-dlp/yt-dlp/wiki/EJS); `brew install deno` (2.0+)
  3. **`app.py`** — startup warning if `deno` missing (`shutil.which`); stale semaphore comment fixed (“Ollama LLM” not Gemma 4)
  4. **Removed** unused **`torch`** / **`openai-whisper`** from dependencies (smaller venv; transcription stays CPU `faster-whisper` only)
  5. **`.gitignore`** — `temp_audio*.m4a`, `app_run.log`; **`uv.lock` no longer ignored** — reproducible installs
  6. **`README.md`** — prerequisites, troubleshooting, tech stack, `uv run`, combined `summary.txt` recipe, log-buffering note
  7. **`generated_scripts/summary.txt`** — combined all per-video `.txt` files with filename headings (regenerate via README snippet)
- **Batch validation (Apr 26, 2026):** 17 URLs in `app.py` — **0 download failures**, **`All tasks completed`** in `app_run.log`; long runs show sparse log during CPU-heavy Whisper (expected).

---

## Test Results

| Run | Version | Output Lines | Quality |
|-----|---------|-------------|---------|
| 1 | CPU only, llama3 | 57 | ✅ Good |
| 2 | GPU openai-whisper MPS | 15 | ❌ Too short |
| 3 | CPU + multi-threading, gemma4:e4b | 35-55 | ⚠️ Inconsistent (summaries) |
| 4 | CPU + qwen2.5:7b-instruct + chunking | 39-83 | ✅ Excellent |

**Batch test (April 16, 2026):** 10 videos, 0 failures, all full-length scripts produced correctly.

**Batch test (April 26, 2026):** 17 videos after Phase 6 — 0 failures, `app_run.log` ends with `All tasks completed.` (Deno + `yt-dlp-ejs` + cookies path stable on this machine).

---

## Project Structure

```
youtube_video2text/
├── app.py                  # Main automation script
├── pyproject.toml          # uv deps; yt-dlp[default] for EJS bundle
├── uv.lock                 # Lockfile — commit with repo for reproducible uv sync
├── .gitignore              # venv, outputs, temp audio, app_run.log (not uv.lock)
├── README.md               # Usage documentation
├── SETUP_STATUS.md         # This file — setup & dev log
├── M1_GPU_FINDINGS.md      # M1 GPU experiment findings & reusable patterns
├── generated_scripts/      # Output directory (auto-created)
│   ├── *.txt               # Generated voiceover scripts (per video)
│   └── summary.txt         # Optional: all scripts merged (see README recipe)
├── failed_urls.txt         # Failed URL log (auto-created on failure)
├── app_run.log             # Optional local tee of a run (gitignored)
└── .venv/                  # Virtual environment (managed by uv)
```

---

## Quick Start

```bash
# 0. Prerequisites: ffmpeg, Deno, Ollama + qwen2.5:7b-instruct (see README)

# 1. Install / sync Python deps
cd youtube_video2text && uv sync

# 2. Edit video_urls in app.py

# 3. Run (Ollama must be listening on localhost)
uv run python app.py

# 4. Check output
ls generated_scripts/
```
