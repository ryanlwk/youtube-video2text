import os
import re
import gc
import shutil
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
import yt_dlp
from faster_whisper import WhisperModel
import ollama

# --- Configuration ---
OLLAMA_MODEL = "qwen2.5:7b-instruct"
WHISPER_MODEL_SIZE = "small"
OUTPUT_DIR = "generated_scripts"
FAILED_LOG = "failed_urls.txt"
MAX_WORKERS = 3  # Max parallel video downloads; transcription/Ollama run one at a time

# Semaphores to prevent memory overload on M1
_transcribe_lock = threading.Semaphore(1)  # faster-whisper: one at a time
_ollama_lock = threading.Semaphore(1)      # Ollama LLM: one at a time
_log_lock = threading.Lock()               # Thread-safe file logging

if not os.path.exists(OUTPUT_DIR):
    os.makedirs(OUTPUT_DIR)

def slugify(text):
    """Sanitize filename"""
    return re.sub(r'[\\/*?:"<>|]', "", text).strip()

def strip_markdown(text):
    """Safety net: remove any markdown the LLM sneaks in."""
    text = re.sub(r'^#+\s+', '', text, flags=re.MULTILINE)
    text = re.sub(r'\*{1,3}([^*\n]+)\*{1,3}', r'\1', text)
    text = re.sub(r'_{1,3}([^_\n]+)_{1,3}', r'\1', text)
    text = re.sub(r'^[-*_]{3,}\s*$', '', text, flags=re.MULTILINE)
    text = re.sub(r'^\s*[-*+]\s+', '', text, flags=re.MULTILINE)
    text = re.sub(r'^\s*\d+\.\s+', '', text, flags=re.MULTILINE)
    text = re.sub(r'\n{3,}', '\n\n', text)
    return text.strip()

def chunk_text(text, max_chars=1200):
    """Split transcript into ~max_chars chunks, breaking at punctuation when possible."""
    chunks = []
    while len(text) > max_chars:
        split_at = max_chars
        # Prefer to break at a natural boundary close to max_chars
        for punct in ['。', '！', '？', '，', '、', '.', '!', '?', ',', ' ']:
            idx = text.rfind(punct, max_chars // 2, max_chars)
            if idx > 0:
                split_at = idx + 1
                break
        chunks.append(text[:split_at].strip())
        text = text[split_at:].strip()
    if text:
        chunks.append(text)
    return chunks

def rewrite_with_ollama(raw_text, video_id):
    """Rewrite transcript chunk-by-chunk to prevent the model from summarizing."""
    system_prompt = (
        "You are a voiceover script editor. "
        "Your ONLY job is to lightly clean the input into a smooth, readable voiceover script. "
        "STRICT LANGUAGE RULE: output MUST be in the exact same language as the input. "
        "English in → English out. Chinese in → Chinese out. Cantonese in → Cantonese out. "
        "Do NOT translate, localize, or convert to any other language. "
        "Keep ALL content and details. Remove only filler words and stutters. "
        "Output ONLY the cleaned script text. No titles, no analysis, no markdown, no explanations."
    )
    chunks = chunk_text(raw_text)
    parts = []
    print(f"[{video_id}]       Rewriting {len(chunks)} chunks...")
    for i, chunk in enumerate(chunks, 1):
        response = ollama.chat(
            model=OLLAMA_MODEL,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user",   "content": chunk},
            ],
            options={"temperature": 0},
        )
        result = strip_markdown(response['message']['content'].strip())
        # Fallback: if output is less than 40% of input length, model likely summarized — use raw chunk
        if len(result) < len(chunk) * 0.4:
            print(f"[{video_id}]       chunk {i}: model summarized, using raw text instead")
            result = chunk.strip()
        parts.append(result)
        print(f"[{video_id}]       chunk {i}/{len(chunks)} done")
    return "\n\n".join(parts)

def _transcribe(audio_file, video_id):
    """Transcribe using faster-whisper on CPU (int8).
    Serialized via semaphore to prevent memory overload on M1."""

    print(f"[{video_id}] [2/4] Transcribing (faster-whisper / CPU)...")
    with _transcribe_lock:
        try:
            model = WhisperModel(WHISPER_MODEL_SIZE, device="cpu", compute_type="int8")
            # language=None = auto-detect (do not force Chinese on English audio)
            segments, info = model.transcribe(audio_file, beam_size=5, language=None)
            raw_text = "".join([segment.text for segment in segments])
            print(f"[{video_id}]       Detected language: {getattr(info, 'language', '?')}")
            del model
            gc.collect()
            print(f"[{video_id}]       ✓ Transcription successful.")
            return raw_text
        except Exception as e:
            print(f"[{video_id}]       ✗ Transcription failed: {e}")
            return None


def process_video(url):
    # 1. Download Audio
    # Use a temporary filename unique to this thread to avoid conflicts
    tmp_id = re.sub(r'[^a-zA-Z0-9]', '_', url[-11:])
    audio_file = f"temp_audio_{tmp_id}.m4a"

    print(f"\n[{tmp_id}] [1/4] Downloading: {url}")
    ydl_opts = {
        # Prefer m4a; fall back to any best audio (webm/opus) — FFmpegExtractAudio → m4a
        'format': 'bestaudio/best/ba/b',
        'outtmpl': audio_file.replace('.m4a', '.%(ext)s'),
        'quiet': True,
        'no_warnings': True,
        'sleep_interval_requests': 2,  # reduce YouTube rate-limit risk on batches
        # Android / web clients often work when the default web path hits "n challenge" failures
        'extractor_args': {'youtube': {'player_client': 'android,web,ios'}},
        'postprocessors': [{
            'key': 'FFmpegExtractAudio',
            'preferredcodec': 'm4a',
            'preferredquality': '192',
        }],
    }
    # YouTube "Sign in to confirm you're not a bot" — use browser cookies (logged-in Chrome, etc.)
    # Disable: YT_COOKIES_BROWSER=  (empty). Or set YT_COOKIES_BROWSER=safari / firefox
    _cookie_browser = os.environ.get("YT_COOKIES_BROWSER", "chrome").strip()
    if _cookie_browser:
        ydl_opts["cookiesfrombrowser"] = (_cookie_browser,)

    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=True)
            video_id = info.get('id', 'unknown_id')
            video_title = slugify(info.get('title', 'untitled'))
    except Exception as e:
        print(f"[{tmp_id}] ✗ Download failed: {e}")
        with _log_lock:
            with open(FAILED_LOG, "a") as f:
                f.write(f"{url}\n")
        return

    # 2. Transcription (faster-whisper CPU, serialized via lock)
    raw_text = _transcribe(audio_file, video_id)
    if raw_text is None:
        if os.path.exists(audio_file): os.remove(audio_file)
        return

    if not raw_text.strip():
        print(f"[{video_id}] Transcription empty. Skipping.")
        if os.path.exists(audio_file): os.remove(audio_file)
        return

    # 3. AI Rewrite (Ollama, serialized via lock to protect memory)
    print(f"[{video_id}] [3/4] Rewriting with Ollama ({OLLAMA_MODEL})...")
    try:
        with _ollama_lock:
            final_script = rewrite_with_ollama(raw_text, video_id)
    except Exception as e:
        print(f"[{video_id}] ✗ AI rewrite failed: {e}")
        if os.path.exists(audio_file): os.remove(audio_file)
        return

    # 4. Save and Cleanup
    file_path = os.path.join(OUTPUT_DIR, f"{video_title}_{video_id}.txt")
    with open(file_path, "w", encoding="utf-8") as f:
        f.write(final_script.strip())

    if os.path.exists(audio_file):
        os.remove(audio_file)

    print(f"[{video_id}] [4/4] ✓ Saved to: {file_path}")

if __name__ == "__main__":
    if not shutil.which("deno"):
        print(
            "WARNING: `deno` not on PATH — yt-dlp may fail YouTube n-challenges (no audio formats).\n"
            "  Install: https://github.com/yt-dlp/yt-dlp/wiki/EJS  (e.g. brew install deno)\n"
        )

    # Add your YouTube URLs here
    video_urls = [
        "https://www.youtube.com/watch?v=2k0jQ1D8aQY",
        "https://www.youtube.com/watch?v=rZj1WHjU_08",
        "https://www.youtube.com/watch?v=FdPBYaw00ZA",
        "https://www.youtube.com/watch?v=Kciq7DwUnYI",
        "https://www.youtube.com/watch?v=nweCmFJRYdw",
        "https://www.youtube.com/watch?v=Pmid3szoUts",
        "https://www.youtube.com/watch?v=YCfGUodQIeA",
        "https://www.youtube.com/watch?v=kZCxLsKH5hQ",
        "https://www.youtube.com/watch?v=FsI9_ad2tUg",
        "https://www.youtube.com/watch?v=myAW46OVE7M",
        "https://www.youtube.com/watch?v=zKpdNwbWurQ",
        "https://www.youtube.com/watch?v=NDtJF1B3fBg",
        "https://www.youtube.com/watch?v=nRgvvFIQyTk",
        "https://www.youtube.com/watch?v=_MLRQyhItGI",
        "https://www.youtube.com/watch?v=SHHmMyswabU",
        "https://www.youtube.com/watch?v=sKMf4U3frz0",
        "https://www.youtube.com/live/iSbegNlJN8w",
    ]

    print(f"Starting batch processing ({len(video_urls)} videos, max {MAX_WORKERS} parallel)...")

    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
        futures = {executor.submit(process_video, url): url for url in video_urls}
        for future in as_completed(futures):
            url = futures[future]
            try:
                future.result()
            except Exception as e:
                print(f"Unexpected error for {url}: {e}")

    print("\nAll tasks completed.")
