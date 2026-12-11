import os
import requests
from pathlib import Path
from dotenv import load_dotenv

# Ensure environment variables are loaded regardless of import order
_backend_env = Path(__file__).parent.parent / ".env"
_root_env = Path(__file__).parent.parent.parent / ".env"
if _backend_env.exists():
    load_dotenv(dotenv_path=_backend_env, override=True)
if _root_env.exists():
    load_dotenv(dotenv_path=_root_env, override=True)

from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_openai import ChatOpenAI
from langchain_core.language_models.chat_models import BaseChatModel

import base64
import json
import time

# ── OpenWebUI JWT token cache with Auto-Expiration Handling ──────────────────
_openwebui_token: str | None = None
_openwebui_token_expiry: float = 0.0

def _is_jwt_expired(token: str) -> bool:
    """Check if a JWT token is expired or within 60s of expiring."""
    try:
        parts = token.split(".")
        if len(parts) != 3:
            return False
        # Decode the payload part (with padding adjustment)
        payload_b64 = parts[1] + "=="
        payload = json.loads(base64.urlsafe_b64decode(payload_b64))
        exp = payload.get("exp")
        if exp and time.time() >= (exp - 60):
            return True
        return False
    except Exception:
        return False

def _fetch_openwebui_token(base_url: str, email: str, password: str, force_refresh: bool = False) -> str | None:
    """Login to OpenWebUI and return a valid JWT Bearer token, auto-refreshing when expired."""
    global _openwebui_token
    if _openwebui_token and not force_refresh and not _is_jwt_expired(_openwebui_token):
        return _openwebui_token
    try:
        resp = requests.post(
            f"{base_url}/api/v1/auths/signin",
            json={"email": email, "password": password},
            timeout=10
        )
        resp.raise_for_status()
        _openwebui_token = resp.json().get("token")
        print(f"[LLM Factory] OpenWebUI login successful for {email}")
        return _openwebui_token
    except Exception as e:
        print(f"[LLM Factory] OpenWebUI login failed: {e}")
        return None

def get_llm(domain: str, fallback_direct: bool = False) -> BaseChatModel:
    """
    Returns the appropriate LLM model dynamically based on domain-specific environment variables,
    falling back to global default environment variables.
    If fallback_direct is True, bypasses proxy to direct Ollama port 11434 on retry.
    """
    domain_upper = domain.upper()

    # 1. Resolve Provider
    provider = os.getenv(f"LLM_PROVIDER_{domain_upper}")
    if not provider:
        provider = os.getenv("LLM_PROVIDER_DEFAULT", "remote").lower()
    else:
        provider = provider.lower()

    # 2. Resolve Model String
    model_name = os.getenv(f"LLM_MODEL_{domain_upper}")
    if not model_name:
        model_name = os.getenv("LLM_MODEL_DEFAULT", "gpt-4")

    # 3. Resolve API Key
    api_key = os.getenv(f"LLM_API_KEY_{domain_upper}")
    if not api_key:
        api_key = os.getenv("LLM_API_KEY_DEFAULT", "dummy-key-if-not-required")

    # 4. Resolve Base URL
    base_url = os.getenv(f"LLM_URL_{domain_upper}")
    if not base_url:
        base_url = os.getenv("LLM_URL_DEFAULT")

    # 5. Instantiate Model
    if provider == "gemini":
        gemini_model = model_name if "gemini" in model_name.lower() else "gemini-3.6-flash"
        google_key = os.getenv("GOOGLE_API_KEY") or (api_key if api_key != "dummy-key-if-not-required" else None)
        return ChatGoogleGenerativeAI(model=gemini_model, temperature=0.0, google_api_key=google_key)

    elif provider == "openwebui":
        # Check if direct Ollama connection should be used to prevent OpenWebUI proxy gateway timeouts
        use_direct = (fallback_direct or os.getenv("USE_DIRECT_OLLAMA", "true").lower() in ["true", "1", "yes"])
        if use_direct and base_url and ":3000" in base_url:
            direct_url = base_url.replace(":3000", ":11434") + "/v1"
            print(f"[LLM Factory] Connecting directly to Ollama at {direct_url} (bypassing OpenWebUI :3000 proxy timeouts)")
            return ChatOpenAI(
                model=model_name,
                temperature=0.1,
                api_key="ollama",
                base_url=direct_url,
                timeout=300.0,
                max_retries=2,
            )

        # Auto-login to OpenWebUI and get a JWT token
        email = os.getenv("OPENWEBUI_EMAIL", "")
        password = os.getenv("OPENWEBUI_PASSWORD", "")
        token = _fetch_openwebui_token(base_url, email, password) or api_key
        return ChatOpenAI(
            model=model_name,
            temperature=0.1,
            api_key=token,
            base_url=f"{base_url}/api",   # → POST {base_url}/api/chat/completions
            timeout=300.0,
            max_retries=3,
        )

    else:
        # Luna defaults to reasoning, which does not accept a custom temperature.
        temperature = None if model_name == "gpt-6-luna" else 0.1
        return ChatOpenAI(
            model=model_name,
            temperature=temperature,
            api_key=api_key,
            base_url=base_url,
            timeout=300.0,
            max_retries=3,
        )
