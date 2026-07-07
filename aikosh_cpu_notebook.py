# ============================================================
# AIKosh Notebook — Scribe Model Server (CPU, 7GB RAM)
# ============================================================
# For AIKosh CPU instance: 3.2 cores, 7GB RAM
#
# INSTRUCTIONS:
# 1. Create a CPU notebook on https://aikosh.indiaai.gov.in
# 2. Copy-paste this into a single notebook cell and run it
# 3. Wait for the public URL to appear
# 4. Update your Care .local.env with the URL
# ============================================================

# ── Step 1: Install dependencies ─────────────────────────────
import subprocess, sys

packages = [
    "flask",
    "openai-whisper",
    "transformers",
    "accelerate",
    "torch",
    "pyngrok",
    "sentencepiece",
    "protobuf",
]
for pkg in packages:
    subprocess.check_call([sys.executable, "-m", "pip", "install", "-q", pkg])

print("✅ All packages installed")

# ── Step 2: Load models ──────────────────────────────────────
import whisper
import torch
from transformers import AutoTokenizer, AutoModelForCausalLM, pipeline
import json, tempfile, os, io, re

# ---- WHISPER (ASR) ----
# "small" = better transcription accuracy (~1GB RAM)
# Options: tiny (~0.5GB), base (~0.5GB), small (~1GB)
WHISPER_SIZE = "small"
print(f"⏳ Loading Whisper model ({WHISPER_SIZE}) on CPU...")
whisper_model = whisper.load_model(WHISPER_SIZE, device="cpu")
print(f"✅ Whisper {WHISPER_SIZE} loaded on CPU")

# ---- CHAT LLM ----
# With 7GB RAM, we use Whisper small (~1GB) + Qwen2.5-1.5B (~3GB)
# Total ~4GB, leaving ~3GB for system overhead — safe margin
#
# Qwen2.5-1.5B-Instruct is much better than TinyLlama at:
#   - Following structured JSON output instructions
#   - Medical/clinical text understanding
#   - Multilingual support (Hindi, Tamil, etc.)
CHAT_MODEL = "Qwen/Qwen2.5-1.5B-Instruct"

print(f"⏳ Loading chat model: {CHAT_MODEL} on CPU (~3GB)...")
tokenizer = AutoTokenizer.from_pretrained(CHAT_MODEL)
chat_model = AutoModelForCausalLM.from_pretrained(
    CHAT_MODEL,
    torch_dtype=torch.float32,   # float32 for CPU
    device_map="cpu",
)
text_gen = pipeline(
    "text-generation",
    model=chat_model,
    tokenizer=tokenizer,
    device=-1,  # -1 = CPU
)
print(f"✅ Chat model loaded: {CHAT_MODEL}")

# ---- MEDICAL NER (Clinical BERT) ----
# Biomedical NER model fine-tuned on clinical text (~0.5GB)
# Extracts: Disease_disorder, Sign_symptom, Medication,
#           Lab_value, Biological_structure, Therapeutic_procedure
#
# IMPORTANT: NER is loaded ON-DEMAND and unloaded after use to avoid OOM.
# With 7GB RAM, keeping Whisper (1GB) + Qwen (3GB) + NER (0.5GB) loaded
# simultaneously leaves too little room for Qwen's generation working memory.
# So we: load NER → extract entities → free NER → then Qwen generates.
NER_MODEL = "d4data/biomedical-ner-all"

import gc

# Pre-download the NER model at startup (so it's cached), then immediately free it
print(f"⏳ Pre-downloading NER model: {NER_MODEL} (~0.5GB)...")
_warmup_ner = pipeline("ner", model=NER_MODEL, aggregation_strategy="simple", device=-1)
del _warmup_ner
gc.collect()
print(f"✅ NER model cached on disk (will load on-demand per request)")
print(f"📊 Estimated RAM usage: ~4GB / 7GB (Whisper 1GB + Qwen 3GB)")


def _clean_ner_word(word):
    """
    Clean up WordPiece subword fragments from BERT tokenizer.
    Removes '##' prefixes, strips noise tokens, and filters junk.
    """
    if not word:
        return ""
    # Remove WordPiece markers
    cleaned = word.replace(" ##", "").replace("## ", "").replace("##", "")
    # Remove isolated punctuation / single chars that are noise
    cleaned = cleaned.strip(" -.,;:")
    return cleaned


def extract_medical_entities(text, confidence_threshold=0.7):
    """
    Load the NER model on-demand, run biomedical NER on text,
    then free the model from memory before returning.
    Returns dict like:
      {"Sign_symptom": ["fever", "cough"], "Medication": ["paracetamol 500mg"], ...}
    """
    if not text or len(text.strip()) < 5:
        return {}

    # Load NER model (from disk cache — takes ~2-3s)
    ner_pipe = pipeline("ner", model=NER_MODEL, aggregation_strategy="simple", device=-1)

    # NER models have a max token limit; process in chunks if text is long
    MAX_CHUNK_CHARS = 2000
    chunks = [text[i:i + MAX_CHUNK_CHARS] for i in range(0, len(text), MAX_CHUNK_CHARS)]

    grouped = {}
    for chunk in chunks:
        try:
            entities = ner_pipe(chunk)
            for ent in entities:
                if ent["score"] < confidence_threshold:
                    continue
                label = ent["entity_group"]
                word = _clean_ner_word(ent["word"])
                if len(word) < 2:  # Skip noise
                    continue
                grouped.setdefault(label, []).append(word)
        except Exception as e:
            print(f"[NER WARNING] Chunk failed: {e}")
            continue

    # Free NER model from memory BEFORE Qwen generates
    del ner_pipe
    gc.collect()
    print(f"[NER] Model unloaded, memory freed for chat generation")

    # Deduplicate, preserving order
    return {k: list(dict.fromkeys(v)) for k, v in grouped.items()}


def format_entity_hints(entities):
    """
    Format extracted entities into a readable hint block for the LLM prompt.
    """
    if not entities:
        return ""

    # Friendly labels for NER entity types
    label_map = {
        "Sign_symptom": "Symptoms/Signs",
        "Disease_disorder": "Diagnoses/Conditions",
        "Medication": "Medications",
        "Lab_value": "Lab Values/Vitals",
        "Biological_structure": "Body Parts/Organs",
        "Therapeutic_procedure": "Procedures/Treatments",
        "Diagnostic_procedure": "Diagnostic Tests",
        "Duration": "Duration",
        "Dosage": "Dosage",
        "Frequency": "Frequency",
        "Date": "Date",
        "Age": "Age",
        "Sex": "Sex/Gender",
        "Clinical_event": "Clinical Events",
        "Nonbiological_location": "Location",
        "Detailed_description": "Details",
    }

    lines = ["[PRE-EXTRACTED MEDICAL ENTITIES (use these for accuracy):"]
    for label, values in entities.items():
        friendly = label_map.get(label, label.replace("_", " ").title())
        lines.append(f"  • {friendly}: {', '.join(values)}")
    lines.append("]")
    return "\n".join(lines)


# ── Step 3: Create Flask API server ──────────────────────────
from flask import Flask, request, jsonify
import threading

app = Flask(__name__)


@app.route("/health", methods=["GET"])
def health():
    return jsonify({
        "status": "ok",
        "device": "cpu",
        "cores": "3.2",
        "ram": "7GB",
        "whisper": WHISPER_SIZE,
        "chat": CHAT_MODEL,
    })


@app.route("/asr", methods=["POST"])
def asr():
    """
    Accepts raw audio bytes (wav/mp3/webm/ogg).
    Returns {"text": "transcribed text"}
    """
    try:
        audio_data = request.get_data()
        if not audio_data:
            return jsonify({"error": "No audio data received"}), 400

        # Write to temp file for whisper
        suffix = ".wav"
        content_type = request.content_type or ""
        if "webm" in content_type:
            suffix = ".webm"
        elif "ogg" in content_type:
            suffix = ".ogg"
        elif "mp3" in content_type or "mpeg" in content_type:
            suffix = ".mp3"

        with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as f:
            f.write(audio_data)
            tmp_path = f.name

        # fp16=False required for CPU
        result = whisper_model.transcribe(tmp_path, language=None, fp16=False)
        os.unlink(tmp_path)

        text = result.get("text", "").strip()
        print(f"[ASR] Transcribed {len(audio_data)} bytes → {len(text)} chars")
        return jsonify({"text": text})

    except Exception as e:
        print(f"[ASR ERROR] {e}")
        return jsonify({"error": str(e)}), 500


@app.route("/chat", methods=["POST"])
def chat():
    """
    Accepts JSON: {"prompt": "...", "transcript": "...", "temperature": 0, "format": "json"}
    If "transcript" is provided, runs Clinical BERT NER to extract medical entities
    and prepends them as hints to the prompt for better accuracy.
    Returns {"choices": [{"message": {"content": "..."}}]}
    """
    try:
        data = request.get_json(force=True)
        prompt = data.get("prompt", "")
        transcript = data.get("transcript", "")  # Optional: raw transcript for NER
        temperature = data.get("temperature", 0.1)
        output_format = data.get("format", "text")

        if not prompt:
            return jsonify({"error": "No prompt provided"}), 400

        # Ensure temperature > 0 for sampling
        if temperature <= 0:
            temperature = 0.01

        # ── NER pre-processing (hybrid approach) ──
        # If transcript is provided, extract medical entities using Clinical BERT
        # and inject them as structured hints into the prompt
        ner_entities = {}
        if transcript:
            import time as _t
            ner_start = _t.time()
            ner_entities = extract_medical_entities(transcript)
            ner_time = _t.time() - ner_start
            print(f"[NER] Extracted {sum(len(v) for v in ner_entities.values())} entities "
                  f"in {ner_time:.1f}s: {dict(ner_entities)}")

            entity_hints = format_entity_hints(ner_entities)
            if entity_hints:
                # Insert entity hints right before the form field instructions
                prompt = entity_hints + "\n\n" + prompt

        # Add JSON instruction if format is json
        if output_format == "json":
            prompt += "\n\nReturn ONLY valid JSON. No explanation, no markdown, just the JSON object."

        # Aggressive truncation to stay within Cloudflare tunnel's ~100s timeout
        # CPU generates ~5-10 tokens/sec, so we need to keep total work low
        max_input_tokens = 2048
        tokens = tokenizer.encode(prompt)
        if len(tokens) > max_input_tokens:
            tokens = tokens[:max_input_tokens]
            prompt = tokenizer.decode(tokens, skip_special_tokens=True)
            print(f"[CHAT] Truncated prompt to {max_input_tokens} tokens")

        # Use GenerationConfig to avoid deprecation warnings
        from transformers import GenerationConfig
        gen_config = GenerationConfig(
            max_new_tokens=384,       # Keep low for CPU speed (< 100s response)
            temperature=temperature,
            do_sample=True,
        )

        generated = text_gen(
            prompt,
            generation_config=gen_config,
            return_full_text=False,
        )

        response_text = generated[0]["generated_text"].strip()

        # If JSON format requested, try to extract JSON
        if output_format == "json":
            json_match = re.search(r'\{.*\}', response_text, re.DOTALL)
            if json_match:
                response_text = json_match.group(0)

        print(f"[CHAT] Prompt {len(prompt)} chars → Response {len(response_text)} chars")

        # Return in OpenAI-compatible format
        return jsonify({
            "choices": [{
                "message": {
                    "role": "assistant",
                    "content": response_text,
                }
            }],
            "ner_entities": ner_entities if ner_entities else None,  # Include NER results for debugging
        })

    except Exception as e:
        print(f"[CHAT ERROR] {e}")
        return jsonify({"error": str(e)}), 500


# ── Step 4: Start tunnel with auto-reconnect ─────────────────
# Keeps the tunnel alive for at least 3 hours with:
#   - Automatic health-check pings every 30 seconds
#   - Auto-reconnect if tunnel drops (3 consecutive failures)
#   - Heartbeat logging every 5 minutes with uptime info
#
# Tunnel priority:
#   1. pycloudflared (no signup needed)
#   2. cloudflared binary via subprocess (no signup needed)
#   3. ngrok (requires free auth token from https://dashboard.ngrok.com)

import subprocess, sys, time, signal, shutil, re as _re
from urllib.request import urlopen, Request
from urllib.error import URLError
from datetime import datetime, timedelta

PORT = 5000
MIN_UPTIME_HOURS = 3          # Minimum hours to keep the server alive
HEALTH_CHECK_INTERVAL = 30    # Seconds between health pings
HEARTBEAT_INTERVAL = 300      # Seconds between heartbeat log messages (5 min)
MAX_CONSECUTIVE_FAILS = 3     # Reconnect after this many failed health checks
MAX_RECONNECT_ATTEMPTS = 50   # Max tunnel reconnection attempts over the session

# Kill any previous process on this port
try:
    subprocess.run(["fuser", "-k", f"{PORT}/tcp"], capture_output=True, timeout=5)
    time.sleep(1)
    print(f"🧹 Cleared port {PORT}")
except Exception:
    pass

# Start Flask in background
def run_flask():
    app.run(host="0.0.0.0", port=PORT, debug=False, use_reloader=False)

flask_thread = threading.Thread(target=run_flask, daemon=True)
flask_thread.start()
time.sleep(2)
print(f"✅ Flask server started on port {PORT}")

# ── Tunnel helper functions ──────────────────────────────────

_cloudflared_proc = None   # Track cloudflared subprocess for cleanup

def _kill_cloudflared():
    """Kill any running cloudflared processes."""
    global _cloudflared_proc
    if _cloudflared_proc is not None:
        try:
            _cloudflared_proc.terminate()
            _cloudflared_proc.wait(timeout=5)
        except Exception:
            try:
                _cloudflared_proc.kill()
            except Exception:
                pass
        _cloudflared_proc = None
    # Also kill any stray cloudflared processes
    try:
        subprocess.run(["pkill", "-f", "cloudflared"], capture_output=True, timeout=5)
        time.sleep(1)
    except Exception:
        pass


def create_tunnel():
    """
    Try to create a tunnel and return the public URL.
    Returns (url, method) or (None, None) on failure.
    """
    global _cloudflared_proc

    # ── Approach 1: pycloudflared ──
    try:
        print("🔗 Trying pycloudflared tunnel...")
        subprocess.check_call(
            [sys.executable, "-m", "pip", "install", "-q", "pycloudflared"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        from pycloudflared import try_cloudflare
        _kill_cloudflared()  # Clean up any previous tunnel
        tunnel = try_cloudflare(port=PORT)
        if hasattr(tunnel, 'tunnel'):
            url = tunnel.tunnel
        elif hasattr(tunnel, 'url'):
            url = tunnel.url
        else:
            url = str(tunnel)
        print(f"✅ pycloudflared tunnel active!")
        return url, "pycloudflared"
    except Exception as e:
        print(f"⚠️  pycloudflared failed: {e}")

    # ── Approach 2: cloudflared binary directly ──
    try:
        print("🔗 Trying cloudflared binary tunnel...")
        if not shutil.which("cloudflared"):
            subprocess.check_call(
                "wget -q https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64 -O /usr/local/bin/cloudflared && chmod +x /usr/local/bin/cloudflared",
                shell=True,
            )
        _kill_cloudflared()  # Clean up any previous tunnel
        proc = subprocess.Popen(
            ["cloudflared", "tunnel", "--url", f"http://localhost:{PORT}"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        )
        _cloudflared_proc = proc
        deadline = time.time() + 30
        while time.time() < deadline:
            line = proc.stderr.readline()
            if not line:
                time.sleep(0.5)
                continue
            if "trycloudflare.com" in line:
                url_match = _re.search(r'https://[a-zA-Z0-9\-]+\.trycloudflare\.com', line)
                if url_match:
                    print(f"✅ Cloudflared binary tunnel active!")
                    return url_match.group(0), "cloudflared"
        proc.terminate()
        print("⚠️  cloudflared binary tunnel timed out")
    except Exception as e:
        print(f"⚠️  cloudflared binary failed: {e}")

    # ── Approach 3: ngrok (requires auth token) ──
    try:
        print("🔗 Trying ngrok tunnel...")
        from pyngrok import ngrok
        # ⚠️  UNCOMMENT the line below and paste your ngrok auth token!
        # ngrok.set_auth_token("PASTE_YOUR_NGROK_AUTH_TOKEN_HERE")
        url = ngrok.connect(PORT, "http").public_url
        print(f"✅ ngrok tunnel active!")
        return url, "ngrok"
    except Exception as e:
        print(f"❌ ngrok also failed: {e}")
        print("💡 To use ngrok, sign up free at https://dashboard.ngrok.com/signup")

    return None, None


def check_tunnel_health(url):
    """
    Ping the tunnel's /health endpoint.
    Returns True if the tunnel is reachable, False otherwise.
    """
    try:
        req = Request(f"{url}/health", method="GET")
        req.add_header("User-Agent", "KeepAlive/1.0")
        resp = urlopen(req, timeout=15)
        return resp.status == 200
    except Exception:
        return False


# ── Create initial tunnel ────────────────────────────────────

public_url, tunnel_method = create_tunnel()

if public_url is None:
    print("\n❌ All tunnel methods failed! Server is running locally at:")
    print(f"   http://localhost:{PORT}")
    print("   You can still access it from within this AIKosh instance.")
else:
    print("\n" + "=" * 60)
    print("🚀 YOUR PUBLIC URL IS:")
    print(f"   {public_url}")
    print("=" * 60)
    print(f"\n📋 Update your Care .local.env with:")
    print(f"   SCRIBE_API_PROVIDER=local")
    print(f"   SCRIBE_LOCAL_ASR_URL={public_url}/asr")
    print(f"   SCRIBE_LOCAL_CHAT_URL={public_url}/chat")
    print(f"\nThen restart Care backend:")
    print(f"   cd /root/UOM/care_v2/care && docker compose -f docker-compose.yaml -f docker-compose.local.yaml up -d --force-recreate backend celery")
    print(f"\n✅ Tunnel will auto-reconnect if it drops!")
    print(f"⏱️  Target uptime: {MIN_UPTIME_HOURS} hours minimum")
    print(f"🔄 Health checks every {HEALTH_CHECK_INTERVAL}s, reconnect after {MAX_CONSECUTIVE_FAILS} failures")
    print(f"⏱️  CPU: ASR ~20-40s, Chat ~30-80s per request")
    print("=" * 60)


# ── Step 5: Keep-alive watchdog with auto-reconnect ──────────

start_time = time.time()
min_uptime_seconds = MIN_UPTIME_HOURS * 3600
consecutive_failures = 0
reconnect_count = 0
last_heartbeat = time.time()

print(f"\n🛡️  Watchdog started — will keep server alive for ≥{MIN_UPTIME_HOURS} hours")
print(f"   Started at: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
print(f"   Earliest shutdown: {(datetime.now() + timedelta(hours=MIN_UPTIME_HOURS)).strftime('%Y-%m-%d %H:%M:%S')}")

try:
    while True:
        time.sleep(HEALTH_CHECK_INTERVAL)
        elapsed = time.time() - start_time
        uptime_str = str(timedelta(seconds=int(elapsed)))

        # ── Health check ──
        if public_url:
            healthy = check_tunnel_health(public_url)
            if healthy:
                consecutive_failures = 0
            else:
                consecutive_failures += 1
                print(f"⚠️  Health check failed ({consecutive_failures}/{MAX_CONSECUTIVE_FAILS}) | Uptime: {uptime_str}")

                # ── Auto-reconnect ──
                if consecutive_failures >= MAX_CONSECUTIVE_FAILS:
                    if reconnect_count >= MAX_RECONNECT_ATTEMPTS:
                        print(f"❌ Max reconnection attempts ({MAX_RECONNECT_ATTEMPTS}) reached. Giving up on tunnel.")
                        public_url = None
                        tunnel_method = None
                    else:
                        reconnect_count += 1
                        print(f"\n🔄 Tunnel down! Reconnecting... (attempt {reconnect_count}/{MAX_RECONNECT_ATTEMPTS})")
                        consecutive_failures = 0

                        # Backoff: wait a bit before reconnecting
                        backoff = min(30, 5 * reconnect_count)
                        print(f"   Waiting {backoff}s before reconnect...")
                        time.sleep(backoff)

                        new_url, new_method = create_tunnel()
                        if new_url:
                            public_url = new_url
                            tunnel_method = new_method
                            print(f"\n{'=' * 60}")
                            print(f"🚀 NEW PUBLIC URL (reconnect #{reconnect_count}):")
                            print(f"   {public_url}")
                            print(f"{'=' * 60}")
                            print(f"\n⚠️  UPDATE your Care .local.env with the new URLs:")
                            print(f"   SCRIBE_LOCAL_ASR_URL={public_url}/asr")
                            print(f"   SCRIBE_LOCAL_CHAT_URL={public_url}/chat")
                            print(f"   Then restart backend + celery containers.\n")
                        else:
                            print(f"❌ Reconnection failed. Will retry on next cycle.")
                            # Will try again after HEALTH_CHECK_INTERVAL

        # ── Periodic heartbeat log ──
        if time.time() - last_heartbeat >= HEARTBEAT_INTERVAL:
            last_heartbeat = time.time()
            remaining = max(0, min_uptime_seconds - elapsed)
            remaining_str = str(timedelta(seconds=int(remaining)))
            status = "🟢 HEALTHY" if public_url and consecutive_failures == 0 else "🟡 DEGRADED" if public_url else "🔴 NO TUNNEL"
            print(f"[Heartbeat] {status} | Uptime: {uptime_str} | Remaining: {remaining_str} | Reconnects: {reconnect_count} | URL: {public_url or 'localhost'}")

        # ── Check minimum uptime ──
        if elapsed >= min_uptime_seconds:
            # Still keep running — only stop on KeyboardInterrupt
            # But log that we've passed minimum uptime
            pass

except KeyboardInterrupt:
    elapsed = time.time() - start_time
    uptime_str = str(timedelta(seconds=int(elapsed)))
    _kill_cloudflared()
    print(f"\n🛑 Server stopped after {uptime_str} uptime ({reconnect_count} reconnects)")
    if elapsed < min_uptime_seconds:
        print(f"⚠️  Stopped before {MIN_UPTIME_HOURS}-hour target!")
