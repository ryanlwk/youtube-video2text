# M1 GPU Findings & Implementation Notes

## Current production stack (April 2026)

**`app.py` uses `faster-whisper` on CPU only** (`device="cpu"`, `compute_type="int8"`, `language=None`). The **`pyproject.toml` in this repo no longer depends on `torch` or `openai-whisper`** — those were only for the experiment below. Ollama still uses Metal on M1 for the rewrite model (`qwen2.5:7b-instruct`) automatically.

---

## Summary

Tested M1 GPU acceleration for Whisper transcription via PyTorch MPS (Metal Performance Shaders). While GPU was technically functional, output quality was inferior to CPU-based `faster-whisper`. **Final decision: CPU-only for transcription, multi-threading for batch speed.**

---

## Problem Background

**Error -12903** — Classic Mac M1 error when using hardware acceleration (VideoToolbox / Metal).

**Root Causes:**
- Chrome or other apps holding GPU resources
- Hardware encoder getting locked by the system
- Metal/VideoToolbox resource contention
- System memory pressure causing GPU instability

---

## Experiment: GPU Transcription on M1

### What Was Tested:

| | Option A | Option B |
|--|----------|----------|
| Library | `openai-whisper` + PyTorch MPS | `faster-whisper` CPU (int8) |
| Device | M1 GPU (Metal) | CPU |
| Speed | ~5 min | ~6.5-8 min |
| Transcript quality | Shorter, gaps | Full, accurate |
| Final script lines | 15 | 41-57 |
| Stability | Can fail under load | Always stable |

### Finding:

`openai-whisper` on MPS produced **shorter, less accurate transcripts** than `faster-whisper` on CPU. This gave the LLM less material to rewrite, resulting in a much shorter final script (15 lines vs 41-57 lines).

**Root cause:** Different internal implementations between the two libraries. `faster-whisper` uses CTranslate2 with int8 quantization which is heavily optimized for accuracy on CPU, while `openai-whisper` on MPS runs in float16 which can produce different segmentation behaviour.

### Decision: Revert to CPU

Quality > Speed for this use case. The ~1.5-2 min speed gain was not worth the quality degradation.

---

## GPU + Fallback Architecture (For Reference)

Even though GPU transcription was reverted, the fallback pattern is documented here for use in other projects.

### Flow:

```
Start Transcription
      │
      ▼
Is MPS (Metal) available?
      │
   YES ──► Try M1 GPU (openai-whisper + MPS)
               │
           SUCCESS ──► Return result ✓
               │
           FAIL ──► torch.mps.empty_cache() + gc.collect()
                         │
                         ▼
               Fall back to CPU (faster-whisper)
                         │
                     SUCCESS ──► Return result ✓
                         │
                     FAIL ──► Return None (log error)
```

### Implementation:

*Historical reference only — not present in current `app.py`.* In production, Whisper uses **`language=None`** (auto-detect); the sample below used **`language="zh"`** for that experiment.

```python
def _transcribe_with_fallback(audio_file, video_id):
    """Try M1 GPU (Metal/MPS) first, fall back to CPU if it fails."""

    with _gpu_lock:
        # --- Attempt 1: M1 GPU via PyTorch MPS ---
        if torch.backends.mps.is_available():
            try:
                import whisper
                model = whisper.load_model("small", device="mps")
                result = model.transcribe(audio_file, language="zh", beam_size=5)
                raw_text = result["text"]
                del model
                torch.mps.empty_cache()  # Critical: release Metal memory
                gc.collect()
                return raw_text
            except Exception as e:
                print(f"⚠️ GPU failed: {e} — falling back to CPU...")
                torch.mps.empty_cache()
                gc.collect()

        # --- Attempt 2: CPU fallback ---
        model = WhisperModel("small", device="cpu", compute_type="int8")
        segments, _ = model.transcribe(audio_file, beam_size=5, language="zh")
        raw_text = "".join([segment.text for segment in segments])
        del model
        gc.collect()
        return raw_text
```

---

## Why Each Library Works the Way It Does

### `faster-whisper` — CPU only (no native Metal)
- Uses **CTranslate2** as backend
- CTranslate2 supports CPU and CUDA (NVIDIA) only
- No native Metal/MPS support
- int8 quantization makes it very efficient on CPU
- **Best for:** Quality transcription on M1 CPU

### `openai-whisper` — Works on M1 GPU
- Uses **PyTorch** as backend
- PyTorch 2.x has native MPS (Metal Performance Shaders) support
- Runs in float16 on MPS
- **Best for:** Speed when quality loss is acceptable (e.g. short clips, simple content)

---

## Critical Memory Management Rules for M1 GPU

```python
# Always in this order after GPU use:
del model                    # 1. Delete model reference
torch.mps.empty_cache()      # 2. Release Metal GPU memory
gc.collect()                 # 3. Python garbage collection
```

**Why this matters:** Failing to clear Metal cache can cause:
- Error -12903 on subsequent GPU operations
- Memory pressure leading to swap usage
- System-wide slowdown

---

## Reusable Pattern for Other Apps

This two-layer fallback pattern applies to **any M1 GPU operation**:

```python
import torch
import gc

def run_with_gpu_fallback(gpu_fn, cpu_fn):
    """Generic M1 GPU-first with CPU fallback."""
    if torch.backends.mps.is_available():
        try:
            result = gpu_fn()
            torch.mps.empty_cache()
            gc.collect()
            return result
        except Exception as e:
            print(f"⚠️ GPU failed: {e} — falling back to CPU...")
            torch.mps.empty_cache()
            gc.collect()
    return cpu_fn()
```

**Applicable to:**
- Video encoding: `h264_videotoolbox` → fallback to `libx264`
- Image processing: CoreML/Metal → fallback to CPU
- Audio transcription: Whisper MPS → fallback to faster-whisper CPU
- LLM inference: MLX/MPS → fallback to CPU

---

## Ollama: Already GPU-Accelerated

Note that **Ollama automatically uses M1 Metal GPU** for inference. No changes needed. This means `qwen2.5:7b-instruct` already benefits from GPU acceleration without any extra code.

You can verify during a run by checking Activity Monitor → GPU History.

---

## LLM Model Findings (Separate from GPU)

During development, `gemma4:e4b` was found to consistently produce structured summaries/analyses instead of voiceover scripts, regardless of prompt engineering. This was a model capability issue unrelated to GPU. The model was replaced with `qwen2.5:7b-instruct`.

| Model | Instruction Following | Chinese Quality | Verdict |
|-------|----------------------|-----------------|---------|
| `gemma4:e4b` | ❌ Ignores strict instructions | Poor | Replaced |
| `qwen2.5:7b-instruct` | ✅ Reliable | Excellent | Current |

---

## Environment

- **Hardware:** MacBook Air M1
- **OS:** macOS darwin 24.6.0
- **Python:** 3.12.12
- **PyTorch (during experiment):** 2.11.x — MPS available ✅, MPS built ✅ *(PyTorch was later removed from this project’s `pyproject.toml` when GPU Whisper was dropped entirely.)*
- **Experiment Date:** April 15, 2026
- **Outcome:** GPU reverted, CPU-only for transcription; `gemma4:e4b` replaced with `qwen2.5:7b-instruct`; **April 2026** stack adds **Deno + `yt-dlp[default]`** for YouTube (see `README.md` / `SETUP_STATUS.md` Phase 6 — unrelated to Whisper GPU but part of the same app).
