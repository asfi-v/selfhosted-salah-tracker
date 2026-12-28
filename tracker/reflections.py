import hashlib
from datetime import date
import requests
from flask import current_app

BUILTIN_REFLECTIONS = [
    "Consistency beats intensity. Even a single focused prayer anchors the entire day.",
    "Pause for a few quiet minutes—everything else can wait while you stand before Allah.",
    "Alhamdulillah for another opportunity to reset your heart and renew your intention.",
    "Small, steady deeds are the most beloved. Keep showing up for your five daily prayers.",
    "If a prayer was missed earlier, do not lose hope—turn back calmly and complete what comes next.",
    "Checking off your prayers together helps build a home filled with calm remembrance.",
    "Take a slow breath before saying Allahu Akbar; let the noise of the day step aside.",
]


def _pick_builtin(user_id: int, day_iso: str, completed_count: int) -> str:
    if completed_count == 5:
        return "MashaAllah, all five prayers logged for this day. May your consistency be blessed."
    digest = hashlib.sha256(f"{user_id}:{day_iso}".encode("utf-8")).digest()
    return BUILTIN_REFLECTIONS[digest[0] % len(BUILTIN_REFLECTIONS)]


def _build_prompt(completed: list[str], missed: list[str], day_iso: str) -> str:
    done_text = ", ".join(completed) if completed else "none yet"
    missed_text = ", ".join(missed) if missed else "none"
    return (
        f"You are a gentle Islamic reflection assistant. On {day_iso}, a household member "
        f"completed: {done_text}. Remaining: {missed_text}. Write a warm, encouraging "
        "reminder in 1-2 short sentences without preaching."
    )


def get_reflection(user_id: int, target_date: date, prayers: list[dict]) -> str:
    day_iso = target_date.isoformat()
    completed = [p["prayer_name"] for p in prayers if p["completed"]]
    missed = [p["prayer_name"] for p in prayers if not p["completed"]]
    fallback = _pick_builtin(user_id, day_iso, len(completed))

    mode = current_app.config.get("REFLECTION_MODE", "builtin")
    model = current_app.config.get("AI_MODEL", "")
    if mode == "builtin" or not model:
        return fallback

    prompt = _build_prompt(completed, missed, day_iso)

    if mode == "ollama":
        ollama_url = current_app.config.get("OLLAMA_URL", "").rstrip("/")
        if not ollama_url:
            return fallback
        try:
            resp = requests.post(
                f"{ollama_url}/api/generate",
                json={"model": model, "prompt": prompt, "stream": False},
                timeout=8,
            )
            resp.raise_for_status()
            text = (resp.json().get("response") or "").strip()
            return text or fallback
        except Exception:
            return fallback

    if mode == "openai_compatible":
        base_url = current_app.config.get("AI_BASE_URL", "").rstrip("/")
        api_key = current_app.config.get("AI_API_KEY", "")
        if not base_url or not api_key:
            return fallback
        try:
            resp = requests.post(
                f"{base_url}/chat/completions",
                headers={"Authorization": f"Bearer {api_key}"},
                json={
                    "model": model,
                    "messages": [{"role": "user", "content": prompt}],
                    "max_tokens": 100,
                },
                timeout=8,
            )
            resp.raise_for_status()
            choices = resp.json().get("choices") or []
            if choices:
                text = (choices[0].get("message", {}).get("content") or "").strip()
                if text:
                    return text
        except Exception:
            return fallback

    return fallback
