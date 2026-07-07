import os

from plugs.manager import PlugManager
from plugs.plug import Plug  # noqa: F401

scribe_plug = Plug(
    name="care_scribe",
    package_name="/care_scribe/",
    version="",
    configs={
        "SCRIBE_API_PROVIDER": os.getenv("SCRIBE_API_PROVIDER", "openai"),
        "SCRIBE_AUDIO_MODEL_NAME": os.getenv("SCRIBE_AUDIO_MODEL_NAME", "whisper-1"),
        "SCRIBE_CHAT_MODEL_NAME": os.getenv("SCRIBE_CHAT_MODEL_NAME", "gpt-4o"),
        "SCRIBE_OPENAI_API_KEY": os.getenv("SCRIBE_OPENAI_API_KEY", ""),
        "SCRIBE_OPENROUTER_API_KEY": os.getenv("SCRIBE_OPENROUTER_API_KEY", ""),
        "SCRIBE_HF_API_KEY": os.getenv("SCRIBE_HF_API_KEY", ""),
        "SCRIBE_HF_BASE_URL": os.getenv("SCRIBE_HF_BASE_URL", ""),
        "SCRIBE_HF_AUDIO_URL": os.getenv("SCRIBE_HF_AUDIO_URL", ""),
        "SCRIBE_HF_CHAT_URL": os.getenv("SCRIBE_HF_CHAT_URL", ""),
        "SCRIBE_LOCAL_ASR_URL": os.getenv("SCRIBE_LOCAL_ASR_URL", ""),
        "SCRIBE_LOCAL_CHAT_URL": os.getenv("SCRIBE_LOCAL_CHAT_URL", ""),
        "SCRIBE_HF_AUDIO_MODEL_NAME": os.getenv("SCRIBE_HF_AUDIO_MODEL_NAME", "openai/whisper-large-v3"),
        "SCRIBE_HF_CHAT_MODEL_NAME": os.getenv("SCRIBE_HF_CHAT_MODEL_NAME", "meta-llama/Meta-Llama-3-8B-Instruct"),
        "SCRIBE_TNC": "",
    },
)

plugs = [scribe_plug]
manager = PlugManager(plugs)
