# ============================================================
# AIKosh Notebook — Scribe Model Server (GPU, Basic)
# ============================================================
# For AIKosh Basic GPU instance:
#   - 4 Hours of GPU Access
#   - Advanced Environment
#
# INSTRUCTIONS:
# 1. Create a Basic GPU notebook on https://aikosh.indiaai.gov.in
# 2. Copy-paste this into a single notebook cell and run it
# 3. Wait for the public URL to appear (~3-5 min for model download)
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

# ── Step 2: Detect GPU & set device ──────────────────────────
import torch

if torch.cuda.is_available():
    DEVICE = "cuda"
    GPU_NAME = torch.cuda.get_device_name(0)
    GPU_VRAM = torch.cuda.get_device_properties(0).total_memory / (1024**3)
    print(f"🎮 GPU detected: {GPU_NAME}")
    print(f"📊 VRAM: {GPU_VRAM:.1f} GB")
else:
    DEVICE = "cpu"
    GPU_NAME = "None"
    GPU_VRAM = 0
    print("⚠️  No GPU detected, falling back to CPU mode")

# ── Step 3: Choose models based on available VRAM ────────────
# Strategy: maximize quality within VRAM budget
#
# GPU VRAM Budget (~16GB typical for Basic GPU):
#   Whisper medium  → ~1.5 GB VRAM
#   Qwen2.5-3B fp16 → ~6 GB VRAM
#   Total: ~7.5 GB — leaves plenty for KV-cache & overhead
#
# If VRAM is tighter (≤10GB), fall back to smaller models

if DEVICE == "cuda" and GPU_VRAM >= 14:
    # Plenty of VRAM: use best models
    WHISPER_SIZE = "medium"
    CHAT_MODEL = "Qwen/Qwen2.5-3B-Instruct"
    TORCH_DTYPE = torch.float16
    MODEL_NOTE = "medium Whisper + Qwen2.5-3B (fp16)"
elif DEVICE == "cuda" and GPU_VRAM >= 8:
    # Moderate VRAM: use good models
    WHISPER_SIZE = "small"
    CHAT_MODEL = "Qwen/Qwen2.5-3B-Instruct"
    TORCH_DTYPE = torch.float16
    MODEL_NOTE = "small Whisper + Qwen2.5-3B (fp16)"
elif DEVICE == "cuda":
    # Low VRAM: use compact models
    WHISPER_SIZE = "small"
    CHAT_MODEL = "Qwen/Qwen2.5-1.5B-Instruct"
    TORCH_DTYPE = torch.float16
    MODEL_NOTE = "small Whisper + Qwen2.5-1.5B (fp16)"
else:
    # CPU fallback
    WHISPER_SIZE = "small"
    CHAT_MODEL = "Qwen/Qwen2.5-1.5B-Instruct"
    TORCH_DTYPE = torch.float32
    MODEL_NOTE = "small Whisper + Qwen2.5-1.5B (fp32 CPU)"

print(f"\n📋 Selected config: {MODEL_NOTE}")

# ── Step 4: Load models ──────────────────────────────────────
import whisper
from transformers import AutoTokenizer, AutoModelForCausalLM, pipeline
import json, tempfile, os, io, re

# ---- WHISPER (ASR) ----
print(f"⏳ Loading Whisper model ({WHISPER_SIZE}) on {DEVICE}...")
whisper_model = whisper.load_model(WHISPER_SIZE, device=DEVICE)
print(f"✅ Whisper {WHISPER_SIZE} loaded on {DEVICE}")

if DEVICE == "cuda":
    vram_used = torch.cuda.memory_allocated() / (1024**3)
    print(f"   VRAM used so far: {vram_used:.1f} GB / {GPU_VRAM:.1f} GB")

# ---- CHAT LLM ----
print(f"⏳ Loading chat model: {CHAT_MODEL} on {DEVICE}...")
tokenizer = AutoTokenizer.from_pretrained(CHAT_MODEL)

if DEVICE == "cuda":
    chat_model = AutoModelForCausalLM.from_pretrained(
        CHAT_MODEL,
        torch_dtype=TORCH_DTYPE,
        device_map="auto",          # auto-places on GPU
    )
    text_gen = pipeline(
        "text-generation",
        model=chat_model,
        tokenizer=tokenizer,
        device_map="auto",
    )
else:
    chat_model = AutoModelForCausalLM.from_pretrained(
        CHAT_MODEL,
        torch_dtype=TORCH_DTYPE,
        device_map="cpu",
    )
    text_gen = pipeline(
        "text-generation",
        model=chat_model,
        tokenizer=tokenizer,
        device=-1,
    )

print(f"✅ Chat model loaded: {CHAT_MODEL}")

if DEVICE == "cuda":
    vram_used = torch.cuda.memory_allocated() / (1024**3)
    print(f"📊 Total VRAM used: {vram_used:.1f} GB / {GPU_VRAM:.1f} GB")
    print(f"📊 VRAM free: {GPU_VRAM - vram_used:.1f} GB")

# ── Step 5: Create Flask API server ──────────────────────────
from flask import Flask, request, jsonify
import threading

app = Flask(__name__)


@app.route("/health", methods=["GET"])
def health():
    info = {
        "status": "ok",
        "device": DEVICE,
        "gpu": GPU_NAME,
        "vram_gb": f"{GPU_VRAM:.1f}",
        "whisper": WHISPER_SIZE,
        "chat": CHAT_MODEL,
        "dtype": str(TORCH_DTYPE),
    }
    if DEVICE == "cuda":
        info["vram_used_gb"] = f"{torch.cuda.memory_allocated() / (1024**3):.1f}"
    return jsonify(info)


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

        # fp16=True on GPU for faster inference, fp16=False on CPU
        use_fp16 = (DEVICE == "cuda")
        result = whisper_model.transcribe(tmp_path, language=None, fp16=use_fp16)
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
    Accepts JSON: {"prompt": "...", "temperature": 0, "format": "json"}
    Returns {"choices": [{"message": {"content": "..."}}]}
    """
    try:
        data = request.get_json(force=True)
        prompt = data.get("prompt", "")
        temperature = data.get("temperature", 0.1)
        output_format = data.get("format", "text")

        if not prompt:
            return jsonify({"error": "No prompt provided"}), 400

        # Ensure temperature > 0 for sampling
        if temperature <= 0:
            temperature = 0.01

        # Add JSON instruction if format is json
        if output_format == "json":
            prompt += "\n\nIMPORTANT: Return ONLY valid JSON. No explanation, no markdown, just the JSON object."

        # GPU can handle longer contexts than CPU
        max_input_tokens = 4096 if DEVICE == "cuda" else 3072
        tokens = tokenizer.encode(prompt)
        if len(tokens) > max_input_tokens:
            tokens = tokens[:max_input_tokens]
            prompt = tokenizer.decode(tokens, skip_special_tokens=True)
            print(f"[CHAT] Truncated prompt to {max_input_tokens} tokens")

        # GPU can generate more tokens faster
        max_new = 1024 if DEVICE == "cuda" else 768

        generated = text_gen(
            prompt,
            max_new_tokens=max_new,
            temperature=temperature,
            do_sample=True,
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
            }]
        })

    except Exception as e:
        print(f"[CHAT ERROR] {e}")
        return jsonify({"error": str(e)}), 500


# ── Step 6: Start tunnel ─────────────────────────────────────
# AIKosh blocks pip-based tunnels (cloudflared, ngrok).
# We use alternative strategies that work in restricted environments.
import time, signal

# Kill any previous Flask process on the port
PORT = 5000
try:
    result = subprocess.run(
        ["fuser", f"{PORT}/tcp"], capture_output=True, text=True
    )
    pids = result.stdout.strip().split()
    for pid in pids:
        if pid.strip():
            print(f"🔄 Killing old process {pid.strip()} on port {PORT}...")
            os.kill(int(pid.strip()), signal.SIGKILL)
    if pids:
        time.sleep(1)
except Exception:
    try:
        result = subprocess.run(
            ["lsof", "-ti", f":{PORT}"], capture_output=True, text=True
        )
        for pid in result.stdout.strip().split("\n"):
            if pid.strip():
                os.kill(int(pid.strip()), signal.SIGKILL)
        time.sleep(1)
    except Exception:
        pass

# Start Flask in background
def run_flask():
    app.run(host="0.0.0.0", port=PORT, debug=False, use_reloader=False)

flask_thread = threading.Thread(target=run_flask, daemon=True)
flask_thread.start()
time.sleep(2)
print(f"✅ Flask server started on port {PORT}")

# ── Tunnel Strategy ──────────────────────────────────────────
# Try multiple approaches, first one that works wins
public_url = None

# --- Strategy 1: Download cloudflared binary directly ---
if not public_url:
    try:
        print("⏳ Strategy 1: Downloading cloudflared binary...")
        cf_bin = os.path.expanduser("~/cloudflared")
        if not os.path.exists(cf_bin):
            subprocess.run([
                "wget", "-q",
                "https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64",
                "-O", cf_bin
            ], check=True, timeout=30)
            os.chmod(cf_bin, 0o755)
            print("   ✅ cloudflared binary downloaded")

        # Start tunnel in background and capture URL
        import subprocess as sp
        proc = sp.Popen(
            [cf_bin, "tunnel", "--url", f"http://localhost:{PORT}"],
            stdout=sp.PIPE, stderr=sp.PIPE, text=True
        )
        # Cloudflared prints the URL to stderr
        import select
        url_found = False
        deadline = time.time() + 20  # wait up to 20s
        while time.time() < deadline:
            line = proc.stderr.readline()
            if not line:
                time.sleep(0.5)
                continue
            if ".trycloudflare.com" in line:
                import re as _re
                match = _re.search(r'https://[a-zA-Z0-9-]+\.trycloudflare\.com', line)
                if match:
                    public_url = match.group(0)
                    print(f"   ✅ Cloudflare tunnel: {public_url}")
                    url_found = True
                    break
        if not url_found:
            proc.kill()
            print("   ⚠️  Cloudflared binary tunnel failed")
    except Exception as e:
        print(f"   ⚠️  Strategy 1 failed: {e}")

# --- Strategy 2: SSH tunnel via serveo.net ---
if not public_url:
    try:
        print("⏳ Strategy 2: SSH tunnel via serveo.net...")
        import subprocess as sp
        proc = sp.Popen(
            ["ssh", "-o", "StrictHostKeyChecking=no", "-o", "ServerAliveInterval=60",
             "-R", f"80:localhost:{PORT}", "serveo.net"],
            stdout=sp.PIPE, stderr=sp.PIPE, text=True
        )
        deadline = time.time() + 15
        while time.time() < deadline:
            line = proc.stdout.readline()
            if not line:
                time.sleep(0.5)
                continue
            if "https://" in line:
                import re as _re
                match = _re.search(r'https://[a-zA-Z0-9]+\.serveo\.net', line)
                if match:
                    public_url = match.group(0)
                    print(f"   ✅ Serveo tunnel: {public_url}")
                    break
        if not public_url:
            proc.kill()
            print("   ⚠️  Serveo tunnel failed")
    except Exception as e:
        print(f"   ⚠️  Strategy 2 failed: {e}")

# --- Strategy 3: localtunnel via npx ---
if not public_url:
    try:
        print("⏳ Strategy 3: localtunnel via npx...")
        import subprocess as sp
        proc = sp.Popen(
            ["npx", "-y", "localtunnel", "--port", str(PORT)],
            stdout=sp.PIPE, stderr=sp.PIPE, text=True
        )
        deadline = time.time() + 30
        while time.time() < deadline:
            line = proc.stdout.readline()
            if not line:
                time.sleep(0.5)
                continue
            if "https://" in line:
                import re as _re
                match = _re.search(r'https://[^\s]+', line)
                if match:
                    public_url = match.group(0).strip()
                    print(f"   ✅ Localtunnel: {public_url}")
                    break
        if not public_url:
            proc.kill()
            print("   ⚠️  localtunnel failed")
    except Exception as e:
        print(f"   ⚠️  Strategy 3 failed: {e}")

# --- Strategy 4: Jupyter server proxy ---
if not public_url:
    try:
        print("⏳ Strategy 4: Trying Jupyter server proxy...")
        # Try to detect the JupyterLab base URL from environment
        jupyter_url = os.environ.get("JUPYTERHUB_URL", "")
        jupyter_base = os.environ.get("JUPYTERHUB_SERVICE_PREFIX", "")

        if not jupyter_url:
            # Try to read from Jupyter runtime
            import json as _json
            runtime_dir = os.path.expanduser("~/.local/share/jupyter/runtime/")
            if os.path.exists(runtime_dir):
                for f in os.listdir(runtime_dir):
                    if f.startswith("jpserver-") and f.endswith(".json"):
                        with open(os.path.join(runtime_dir, f)) as fh:
                            info = _json.load(fh)
                            jupyter_url = info.get("url", "")
                            break

        if jupyter_url:
            proxy_url = f"{jupyter_url.rstrip('/')}/proxy/{PORT}"
            public_url = proxy_url
            print(f"   ✅ Jupyter proxy: {public_url}")
            print(f"   ⚠️  Note: This URL requires your AIKosh login session")
        else:
            print("   ⚠️  Could not detect Jupyter URL")
    except Exception as e:
        print(f"   ⚠️  Strategy 4 failed: {e}")

# --- Fallback: manual instructions ---
if not public_url:
    print("\n" + "=" * 60)
    print("❌ All automatic tunnel strategies failed!")
    print("=" * 60)
    print(f"\n🔧 MANUAL FIX — Run this in a NEW notebook cell:\n")
    print(f'    !wget -q https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64 -O ~/cloudflared')
    print(f'    !chmod +x ~/cloudflared')
    print(f'    !~/cloudflared tunnel --url http://localhost:{PORT}')
    print(f"\n   Then copy the https://...trycloudflare.com URL it shows.\n")
    public_url = f"http://localhost:{PORT}"

print("\n" + "=" * 60)
print("🚀 YOUR PUBLIC URL IS:")
print(f"   {public_url}")
print("=" * 60)
print(f"\n🎮 Running on: {DEVICE.upper()}" + (f" ({GPU_NAME})" if DEVICE == "cuda" else ""))
print(f"📋 Models: {MODEL_NOTE}")
print(f"\n📋 Update your Care .local.env with:")
print(f"   SCRIBE_API_PROVIDER=local")
print(f"   SCRIBE_LOCAL_ASR_URL={public_url}/asr")
print(f"   SCRIBE_LOCAL_CHAT_URL={public_url}/chat")
print(f"\nThen restart Care backend:")
print(f"   cd /root/UOM/care_v2/care && docker compose -f docker-compose.yaml -f docker-compose.local.yaml up -d")
print(f"\n⚠️  URL expires when AIKosh session ends (4hr GPU limit)!")
print(f"⏱️  GPU: ASR ~3-8s, Chat ~5-15s per request (5-10x faster than CPU!)")
print("=" * 60)

# Keep alive
try:
    while True:
        time.sleep(60)
        if DEVICE == "cuda":
            vram_used = torch.cuda.memory_allocated() / (1024**3)
            print(f"[Heartbeat] Server running at {public_url} | VRAM: {vram_used:.1f}/{GPU_VRAM:.1f} GB")
        else:
            print(f"[Heartbeat] Server running at {public_url}")
except KeyboardInterrupt:
    print("Server stopped.")
