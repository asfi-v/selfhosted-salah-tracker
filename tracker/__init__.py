import os
import secrets
from flask import Flask
from werkzeug.middleware.proxy_fix import ProxyFix

from . import db
from .config import load_settings
from .routes import bp


def _resolve_secret_key(data_dir: str) -> str:
    env_key = os.environ.get("SECRET_KEY", "").strip()
    if env_key:
        return env_key

    os.makedirs(data_dir, exist_ok=True)
    key_path = os.path.join(data_dir, ".secret_key")
    if os.path.exists(key_path):
        try:
            with open(key_path, "r", encoding="utf-8") as handle:
                existing = handle.read().strip()
                if existing:
                    return existing
        except OSError:
            pass

    generated = secrets.token_hex(32)
    try:
        with open(key_path, "w", encoding="utf-8") as handle:
            handle.write(generated)
        os.chmod(key_path, 0o600)
    except OSError:
        pass
    return generated


def create_app(test_config: dict | None = None) -> Flask:
    base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    app = Flask(
        __name__,
        template_folder=os.path.join(base_dir, "templates"),
        static_folder=os.path.join(base_dir, "static"),
    )

    data_dir = os.environ.get("DATA_DIR", os.path.join(base_dir, "data"))
    app.config.from_mapping(
        DATA_DIR=data_dir,
        DATABASE_PATH=os.path.join(data_dir, "tracker.db"),
        SETTINGS_PATH=os.path.join(data_dir, "settings.json"),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        REFLECTION_MODE=os.environ.get("REFLECTION_MODE", "builtin").strip().lower(),
        OLLAMA_URL=os.environ.get("OLLAMA_URL", "http://host.docker.internal:11434").strip(),
        AI_BASE_URL=os.environ.get("AI_BASE_URL", "").strip(),
        AI_API_KEY=os.environ.get("AI_API_KEY", "").strip(),
        AI_MODEL=os.environ.get("AI_MODEL", "").strip(),
    )

    if test_config:
        app.config.update(test_config)
        if "DATA_DIR" in test_config:
            app.config.setdefault("DATABASE_PATH", os.path.join(test_config["DATA_DIR"], "tracker.db"))
            app.config.setdefault("SETTINGS_PATH", os.path.join(test_config["DATA_DIR"], "settings.json"))

    app.config["SECRET_KEY"] = (
        test_config.get("SECRET_KEY")
        if test_config and test_config.get("SECRET_KEY")
        else _resolve_secret_key(app.config["DATA_DIR"])
    )

    if os.environ.get("TRUST_PROXY", "1") == "1":
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1, x_prefix=1)

    os.makedirs(app.config["DATA_DIR"], exist_ok=True)
    db.init_app(app)

    # Ensure settings file exists on startup for fresh installs.
    load_settings(app.config["SETTINGS_PATH"])

    app.register_blueprint(bp)
    return app
