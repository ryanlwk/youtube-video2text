# YouTube Video to Text Script Generator

Automated tool to transcribe YouTube videos and generate voiceover scripts using 100% local processing.

## Features

- **100% Local Processing** — No API tokens required, zero ongoing cost
- **M1 Mac Optimized** — Memory-efficient CPU-based processing with semaphore protection
- **Parallel Batch Processing** — Up to 3 videos downloaded simultaneously via multi-threading
- **Language-Preserving** — Output stays in the original language of the video (no forced translation)
- **Chunked LLM Rewriting** — Transcript split into ~1200-char chunks to prevent summarization
- **Fallback Safety Net** — If any chunk output is too short (likely summarized), raw transcript is used instead
- **Error Handling** — Failed URLs logged to `failed_urls.txt`, script never crashes mid-batch
- **YouTube reliability** — `yt-dlp[default]` ships **`yt-dlp-ejs`** challenge solvers; **Deno** on your PATH runs them (see [EJS wiki](https://github.com/yt-dlp/yt-dlp/wiki/EJS))
- **Startup check** — If `deno` is missing, `app.py` prints a warning before batch work begins

## Architecture

```
ThreadPoolExecutor (max 3 parallel downloads)
        │
        ├── Video 1 ──► Download ──► _transcribe_lock ──► faster-whisper CPU ──► _ollama_lock ──► qwen2.5 (chunked) ──► Save
        ├── Video 2 ──► Download ──► (waits) ──────────► faster-whisper CPU ──► (waits) ─────► qwen2.5 (chunked) ──► Save
        └── Video 3 ──► Download ──► (waits) ──────────► faster-whisper CPU ──► (waits) ─────► qwen2.5 (chunked) ──► Save
```

**Key design:** Downloads run in parallel (I/O-bound). Transcription and Ollama are serialized via semaphores to protect M1 memory. Each transcript is split into ~1200-char chunks and rewritten one chunk at a time.

## Prerequisites

1. **Install uv** (Python package manager):
   ```bash
   curl -LsSf https://astral.sh/uv/install.sh | sh
   ```

2. **Install ffmpeg**:
   ```bash
   brew install ffmpeg
   ```

3. **Install Deno (yt-dlp EJS / YouTube JS challenges)** — required for reliable YouTube downloads with the PyPI build:
   ```bash
   brew install deno
   ```
   Minimum Deno **2.0+**. See [yt-dlp EJS wiki](https://github.com/yt-dlp/yt-dlp/wiki/EJS). This project uses **`yt-dlp[default]`**, which installs **`yt-dlp-ejs`** solver scripts when you run **`uv sync`** (no extra `remote_components` flags needed).

4. **Install and setup Ollama**:
   ```bash
   brew install ollama
   ollama serve                        # Keep running in one terminal
   ollama pull qwen2.5:7b-instruct     # Pull model (~4.7GB)
   ```

## Installation

```bash
uv sync
```

Commit **`uv.lock`** with the repo when you change dependencies so installs stay reproducible.

## Usage

1. **Edit the URL list** in `app.py`:
   ```python
   video_urls = [
       "https://www.youtube.com/watch?v=VIDEO_ID_1",
       "https://www.youtube.com/watch?v=VIDEO_ID_2",
   ]
   ```

2. **Run** (from repo root; Ollama must be running):
   ```bash
   uv run python app.py
   ```
   Or with a venv already activated: `python app.py`. For live logs while piping: `PYTHONUNBUFFERED=1 uv run python app.py 2>&1 | tee app_run.log`

3. **Find outputs** in `generated_scripts/`:
   - Individual scripts: `[Video_Title]_[Video_ID].txt`
   - Failed URLs: `failed_urls.txt` (append-only on download failures)

4. **Optional — merge all scripts into one file** (`generated_scripts/summary.txt`), each section headed by the source filename:

   ```bash
   cd /path/to/youtube_video2text && uv run python <<'PY'
   from pathlib import Path
   root, out = Path("generated_scripts"), Path("generated_scripts/summary.txt")
   parts = []
   for f in sorted(root.glob("*.txt"), key=lambda p: p.name.lower()):
       if f.name == "summary.txt":
           continue
       text = f.read_text(encoding="utf-8", errors="replace").rstrip()
       parts.append(f"{f.name}\n{'=' * len(f.name)}\n\n{text}")
   out.write_text("\n\n\n".join(parts) + "\n", encoding="utf-8")
   print("Wrote", out, len(parts), "sections")
   PY
   ```

## Configuration

```python
OLLAMA_MODEL       = "qwen2.5:7b-instruct"  # LLM for script rewriting
WHISPER_MODEL_SIZE = "small"                 # Whisper model size
OUTPUT_DIR         = "generated_scripts"
FAILED_LOG         = "failed_urls.txt"
MAX_WORKERS        = 3                       # Max parallel downloads
```

**YouTube download issues:** optional env `YT_COOKIES_BROWSER` (default `chrome`) passes cookies from that browser to yt-dlp. Set to empty to disable: `YT_COOKIES_BROWSER= python app.py`.

## Tech Stack

| Component | Library | Role |
|-----------|---------|------|
| Audio download | `yt-dlp[default]` + Deno | YouTube audio (m4a); `default` extra bundles `yt-dlp-ejs`; Deno runs challenge scripts |
| Transcription | `faster-whisper` (CPU int8) | Speech-to-text, auto language (`language=None`) |
| Script rewriting | `ollama` + `qwen2.5:7b-instruct` | Voiceover script cleanup, language-preserving |
| Chunking | custom `chunk_text()` | Splits transcript to prevent LLM summarization |
| Parallelism | `ThreadPoolExecutor` | Parallel downloads |
| Memory safety | `threading.Semaphore` | Prevent M1 memory overload |

## Performance (approximate, M1 MacBook Air)

| Videos | Est. Total Time |
|--------|----------------|
| 1 | ~25-35 min |
| 5 | ~2-2.5 hrs |
| 10 | ~4-5 hrs |

*Transcription ~15 min/video (CPU). Ollama chunked rewriting ~10-15 min/video. Downloads run in parallel and overlap.*

## Troubleshooting

**Ollama not responding:**
```bash
pgrep -fl ollama      # Check if running
open -a Ollama        # Restart if needed
```

**Output looks like a summary instead of a script:**
- This is handled automatically — the fallback uses the raw transcript if the model output is too short
- If persistent, try reducing `max_chars` in `chunk_text()` (e.g. `800`)

**Memory issues:**
- Close other apps (especially Chrome) during processing
- Reduce `MAX_WORKERS = 2` in `app.py`
- Use smaller model: `WHISPER_MODEL_SIZE = "tiny"`

**YouTube: “Requested format is not available”, only storyboards, or n-challenge warnings:**
- Install **Deno** and ensure `deno` is on your `PATH` (`which deno`). `app.py` warns at startup if `deno` is missing.
- Run **`uv sync`** so **`yt-dlp-ejs`** is installed (`yt-dlp[default]` in `pyproject.toml`).
- If formats are still empty with **cookies**, try `YT_COOKIES_BROWSER=` (Android client is skipped when cookies are used; EJS + web client should still list audio).

**Log looks “stuck” during a run:**
- Long **Whisper** passes may print nothing for a long time; check CPU with `ps` / Activity Monitor. Use `PYTHONUNBUFFERED=1` if you pipe to a file.

**Poor transcript quality:**
- Try a larger Whisper size in `app.py` (e.g. `"medium"`) if RAM allows
- If the video is always one language, you can pass `language="..."` to `model.transcribe()` in `_transcribe()` for more stable decoding (no translation—same speech, fixed ISO code)

## License

MIT
