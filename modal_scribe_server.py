
# ============================================================
# Modal Scribe Server — GPU-Accelerated AI for Care V2
# ============================================================
# Deploys Whisper Large V3 (ASR) + Qwen2.5-7B-Instruct (Chat)
# on Modal's serverless GPU infrastructure.
#
# Models are pre-downloaded during image build (not at runtime),
# so cold starts are fast (~30s to load into GPU, no downloads).
#
# USAGE:
#   modal serve modal_scribe_server.py   # Dev mode (temporary URL)
#   modal deploy modal_scribe_server.py  # Production (permanent URL)
#
# Then update Care .local.env:
#   SCRIBE_API_PROVIDER=local
#   SCRIBE_LOCAL_ASR_URL=<modal_url>/asr
#   SCRIBE_LOCAL_CHAT_URL=<modal_url>/chat
# ============================================================

import modal

# ── Model Configuration ──────────────────────────────────────
WHISPER_MODEL = "large-v3"
CHAT_MODEL = "Qwen/Qwen2.5-7B-Instruct"
MODEL_CACHE_DIR = "/model-cache"

# ── Container Image ──────────────────────────────────────────
# Pre-download all models during image build so they're baked
# into the container. Cold starts only need to load from disk
# to GPU memory (~30s), no HuggingFace downloads needed.


def download_models():
    """Download models during image build (runs once, cached forever)."""
    import whisper
    import os

    os.makedirs(MODEL_CACHE_DIR, exist_ok=True)

    # Download Whisper model (saves to default cache)
    print(f"⏳ Pre-downloading Whisper {WHISPER_MODEL}...")
    whisper.load_model(WHISPER_MODEL, device="cpu")
    print(f"✅ Whisper {WHISPER_MODEL} cached")

    # Download Qwen model to cache dir
    print(f"⏳ Pre-downloading {CHAT_MODEL}...")
    from transformers import AutoTokenizer, AutoModelForCausalLM, BitsAndBytesConfig

    AutoTokenizer.from_pretrained(CHAT_MODEL, cache_dir=MODEL_CACHE_DIR)
    AutoModelForCausalLM.from_pretrained(
        CHAT_MODEL,
        cache_dir=MODEL_CACHE_DIR,
        torch_dtype="auto",
    )
    print(f"✅ {CHAT_MODEL} cached")


scribe_image = (
    modal.Image.debian_slim(python_version="3.11")
    .apt_install("ffmpeg")
    .pip_install(
        "openai-whisper",
        "torch",
        "transformers",
        "accelerate",
        "bitsandbytes",
        "sentencepiece",
        "protobuf",
        "fastapi[standard]",
    )
    .run_function(download_models)  # Pre-download models into the image
)

app = modal.App("care-scribe-server", image=scribe_image)


# ── ASGI Web App ─────────────────────────────────────────────

@app.function(
    gpu="T4",                    # 16GB VRAM
    scaledown_window=300,        # Keep warm 5 min after last request
    timeout=600,                 # Max 10 min per request
)
@modal.concurrent(max_inputs=2)  # Limit concurrency to prevent OOM
@modal.asgi_app()
def serve():
    """
    FastAPI app with GPU-accelerated Scribe endpoints.
    Models are loaded from pre-downloaded cache at container start.
    """
    import json
    import re
    import datetime
    import tempfile
    import os
    from contextlib import asynccontextmanager

    from fastapi import FastAPI, Request
    from fastapi.middleware.cors import CORSMiddleware

    models = {}

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        """Load pre-downloaded models into GPU memory."""
        import whisper
        import torch
        from transformers import AutoTokenizer, AutoModelForCausalLM, BitsAndBytesConfig

        print("⏳ Loading Whisper from cache to GPU...")
        models["whisper"] = whisper.load_model(WHISPER_MODEL, device="cuda")
        print("✅ Whisper loaded")

        # 4-bit quantization: reduces Qwen from ~14GB → ~4GB VRAM
        bnb_config = BitsAndBytesConfig(
            load_in_4bit=True,
            bnb_4bit_compute_dtype=torch.float16,
            bnb_4bit_quant_type="nf4",
            bnb_4bit_use_double_quant=True,
        )

        print("⏳ Loading Qwen (4-bit quantized) from cache to GPU...")
        models["tokenizer"] = AutoTokenizer.from_pretrained(
            CHAT_MODEL, cache_dir=MODEL_CACHE_DIR
        )
        models["chat"] = AutoModelForCausalLM.from_pretrained(
            CHAT_MODEL,
            cache_dir=MODEL_CACHE_DIR,
            quantization_config=bnb_config,
            device_map="auto",
        )
        models["chat"].eval()
        print("✅ Qwen loaded (4-bit, ~4GB VRAM)")

        device = "cuda" if torch.cuda.is_available() else "cpu"
        models["device"] = device
        print(f"🚀 All models ready on {device}")

        yield

        del models["whisper"]
        del models["chat"]
        del models["tokenizer"]

    web_app = FastAPI(
        title="Care Scribe API",
        description="GPU-accelerated AI for Care V2",
        lifespan=lifespan,
    )

    # Allow CORS for Care frontend/backend
    web_app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @web_app.get("/health")
    async def health():
        return {
            "status": "ok",
            "device": "gpu",
            "gpu": "T4",
            "vram": "16GB",
            "whisper": WHISPER_MODEL,
            "chat": CHAT_MODEL,
            "platform": "modal",
        }

    @web_app.post("/asr")
    async def asr(request: Request):
        """
        Audio transcription. Accepts raw audio bytes.
        Returns {"text": "transcribed text"}
        """
        try:
            audio_data = await request.body()
            if not audio_data:
                return {"error": "No audio data received"}

            content_type = request.headers.get("content-type", "")
            suffix = ".wav"
            if "webm" in content_type:
                suffix = ".webm"
            elif "ogg" in content_type:
                suffix = ".ogg"
            elif "mp3" in content_type or "mpeg" in content_type:
                suffix = ".mp3"

            with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as f:
                f.write(audio_data)
                tmp_path = f.name

            result = models["whisper"].transcribe(
                tmp_path, language=None, fp16=True,
            )
            os.unlink(tmp_path)

            # Free VRAM after transcription to reduce fragmentation
            import torch
            torch.cuda.empty_cache()

            text = result.get("text", "").strip()
            print(f"[ASR] {len(audio_data)} bytes → {len(text)} chars")
            return {"text": text}

        except Exception as e:
            print(f"[ASR ERROR] {e}")
            return {"error": str(e)}

    @web_app.post("/chat")
    async def chat(request: Request):
        """
        Clinical JSON extraction.
        Accepts: {"prompt": "...", "transcript": "...", "temperature": 0, "format": "json"}
        Returns: {"choices": [{"message": {"content": "..."}}]}
        """
        import torch

        try:
            data = await request.json()
            prompt = data.get("prompt", "")
            temperature = data.get("temperature", 0.1)
            output_format = data.get("format", "text")

            if not prompt:
                return {"error": "No prompt provided"}

            if temperature <= 0:
                temperature = 0.01

            full_prompt = prompt

            if output_format == "json":
                full_prompt += (
                    "\n\nIMPORTANT INSTRUCTIONS:"
                    "\n- Return ONLY valid JSON. No explanation, no markdown."
                    "\n- For date fields, convert relative durations to YYYY-MM-DD."
                    f"\n- Today's date is {datetime.datetime.now().strftime('%Y-%m-%d')}."
                    "\n- For boolean fields, return true or false (unquoted)."
                    "\n- Use null for unknown/unmentioned values."
                    "\n- Do NOT echo field descriptions — extract actual values."
                )

            tokenizer = models["tokenizer"]
            chat_model = models["chat"]
            device = models["device"]

            messages = [{"role": "user", "content": full_prompt}]
            text_input = tokenizer.apply_chat_template(
                messages, tokenize=False, add_generation_prompt=True,
            )

            model_inputs = tokenizer(
                [text_input], return_tensors="pt",
                truncation=True, max_length=4096,
            ).to(device)

            with torch.no_grad():
                generated_ids = chat_model.generate(
                    **model_inputs,
                    max_new_tokens=1024,
                    temperature=temperature,
                    do_sample=True,
                    top_p=0.9,
                    repetition_penalty=1.1,
                )

            # Free VRAM after generation
            torch.cuda.empty_cache()

            generated_ids = [
                output_ids[len(input_ids):]
                for input_ids, output_ids in zip(
                    model_inputs.input_ids, generated_ids
                )
            ]
            response_text = tokenizer.batch_decode(
                generated_ids, skip_special_tokens=True
            )[0].strip()

            if output_format == "json":
                json_match = re.search(r'\{.*\}', response_text, re.DOTALL)
                if json_match:
                    response_text = json_match.group(0)

            print(f"[CHAT] {len(full_prompt)}→{len(response_text)} chars")

            return {
                "choices": [{
                    "message": {
                        "role": "assistant",
                        "content": response_text,
                    }
                }],
            }

        except Exception as e:
            print(f"[CHAT ERROR] {e}")
            return {"error": str(e)}

    return web_app


# ── Local Testing ────────────────────────────────────────────

@app.local_entrypoint()
def test():
    print("=" * 60)
    print("🚀 Care Scribe Server — Modal GPU")
    print("=" * 60)
    print("\n  modal serve modal_scribe_server.py   # Dev")
    print("  modal deploy modal_scribe_server.py  # Prod")
    print("\nEndpoints:")
    print("  GET  /health  — Health check")
    print("  POST /asr     — Audio → Text (Whisper Large V3)")
    print("  POST /chat    — Text → JSON (Qwen2.5-7B-Instruct)")
    print("=" * 60)
