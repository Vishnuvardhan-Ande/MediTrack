"""MediTrack Flask application factory and secure server-side sessions."""

from __future__ import annotations

import hmac
import json
import os
import secrets
import sqlite3
import time
from pathlib import Path
from typing import Any, cast

from flask import Flask, abort, request, session
from flask.sessions import SessionInterface, SessionMixin

MAX_IMAGE_BYTES = 8 * 1024 * 1024
MAX_IMAGE_FILES = 10
UPLOAD_REQUEST_OVERHEAD_BYTES = 2 * 1024 * 1024


class ServerSideSession(dict[str, Any], SessionMixin):
    """A cookie carries only a random id; Supabase tokens remain in server-side storage."""

    def __init__(self, initial: dict[str, Any] | None = None, sid: str | None = None):
        super().__init__(initial or {})
        self.sid = sid or secrets.token_urlsafe(32)
        self.modified = False

    def __setitem__(self, key: str, value: Any) -> None:
        super().__setitem__(key, value)
        self.modified = True

    def __delitem__(self, key: str) -> None:
        super().__delitem__(key)
        self.modified = True

    def clear(self) -> None:
        super().clear()
        self.modified = True


class SQLiteSessionInterface(SessionInterface):
    """Private SQLite-backed sessions with hashed, keyed session identifiers."""

    session_class = ServerSideSession

    def __init__(self, database_path: Path, secret_key: str):
        self.database_path = database_path
        self.secret_key = secret_key.encode("utf-8")
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    def _digest(self, sid: str) -> str:
        return hmac.new(self.secret_key, sid.encode("utf-8"), "sha256").hexdigest()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.database_path, timeout=10)
        connection.execute("PRAGMA journal_mode=WAL")
        connection.execute(
            "CREATE TABLE IF NOT EXISTS web_sessions ("
            "sid_hash TEXT PRIMARY KEY, data TEXT NOT NULL, expires_at REAL NOT NULL)"
        )
        return connection

    def _initialize(self) -> None:
        with self._connect() as connection:
            connection.execute("DELETE FROM web_sessions WHERE expires_at <= ?", (time.time(),))
        try:
            os.chmod(self.database_path, 0o600)
        except OSError:
            pass

    def open_session(self, app: Flask, request: Any) -> ServerSideSession:
        sid = request.cookies.get(app.config["SESSION_COOKIE_NAME"])
        if sid:
            with self._connect() as connection:
                row = connection.execute(
                    "SELECT data, expires_at FROM web_sessions WHERE sid_hash = ?",
                    (self._digest(sid),),
                ).fetchone()
            if row and row[1] > time.time():
                try:
                    return self.session_class(json.loads(row[0]), sid=sid)
                except (TypeError, json.JSONDecodeError):
                    pass
        return self.session_class()

    def save_session(self, app: Flask, session: SessionMixin, response: Any) -> None:
        server_session = cast(ServerSideSession, session)
        cookie_name = app.config["SESSION_COOKIE_NAME"]
        cookie_path = app.config.get("SESSION_COOKIE_PATH") or "/"
        cookie_domain = app.config.get("SESSION_COOKIE_DOMAIN")
        secure = bool(app.config.get("SESSION_COOKIE_SECURE", True))
        same_site = app.config.get("SESSION_COOKIE_SAMESITE", "None")
        http_only = bool(app.config.get("SESSION_COOKIE_HTTPONLY", True))

        if not server_session:
            if getattr(server_session, "sid", None):
                with self._connect() as connection:
                    connection.execute(
                        "DELETE FROM web_sessions WHERE sid_hash = ?",
                        (self._digest(server_session.sid),),
                    )
            response.delete_cookie(
                cookie_name,
                path=cookie_path,
                domain=cookie_domain,
                secure=secure,
                httponly=http_only,
                samesite=same_site,
            )
            return

        lifetime = app.permanent_session_lifetime.total_seconds() if server_session.permanent else 86400
        expires_at = time.time() + lifetime
        payload = json.dumps(dict(server_session), separators=(",", ":"))
        with self._connect() as connection:
            connection.execute(
                "INSERT INTO web_sessions (sid_hash, data, expires_at) VALUES (?, ?, ?) "
                "ON CONFLICT(sid_hash) DO UPDATE SET data=excluded.data, expires_at=excluded.expires_at",
                (self._digest(server_session.sid), payload, expires_at),
            )
            connection.execute("DELETE FROM web_sessions WHERE expires_at <= ?", (time.time(),))
        try:
            os.chmod(self.database_path, 0o600)
        except OSError:
            pass

        response.set_cookie(
            cookie_name,
            server_session.sid,
            max_age=int(lifetime),
            path=cookie_path,
            domain=cookie_domain,
            secure=secure,
            httponly=http_only,
            samesite=same_site,
        )


def create_app(test_config: dict[str, Any] | None = None) -> Flask:
    project_root = Path(__file__).resolve().parent.parent
    app = Flask(
        __name__,
        instance_relative_config=True,
        instance_path=str(project_root / "instance"),
        static_folder=str(project_root / "static"),
        template_folder=str(project_root / "templates"),
    )
    app.config.from_mapping(
        SECRET_KEY=os.environ.get("FLASK_SECRET_KEY") or secrets.token_hex(32),
        SUPABASE_URL=os.environ.get("SUPABASE_URL", "").strip().rstrip("/"),
        SUPABASE_ANON_KEY=os.environ.get("SUPABASE_ANON_KEY", "").strip(),
        SESSION_COOKIE_NAME="meditrack_sid",
        SESSION_COOKIE_HTTPONLY=True,
        # Public HTTPS Preview reaches the development process over internal HTTP.
        SESSION_COOKIE_SECURE=os.environ.get("SESSION_COOKIE_SECURE", "false").lower() == "true",
        SESSION_COOKIE_SAMESITE=os.environ.get("SESSION_COOKIE_SAMESITE", "Lax"),
        PERMANENT_SESSION_LIFETIME=60 * 60 * 24 * 7,
        MAX_CONTENT_LENGTH=MAX_IMAGE_BYTES * MAX_IMAGE_FILES + UPLOAD_REQUEST_OVERHEAD_BYTES,
        MAX_IMAGE_BYTES=MAX_IMAGE_BYTES,
        MAX_IMAGE_FILES=MAX_IMAGE_FILES,
        SUPABASE_STORAGE_BUCKET="medicine-images",
        GEMINI_API_KEY=os.environ.get("GEMINI_API_KEY", "").strip(),
        GEMINI_MODEL=os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite").strip(),
    )
    if test_config:
        app.config.update(test_config)
        if test_config.get("TEST_INSTANCE_PATH"):
            app.instance_path = str(test_config["TEST_INSTANCE_PATH"])
    Path(app.instance_path).mkdir(parents=True, exist_ok=True)
    app.session_interface = SQLiteSessionInterface(
        Path(app.instance_path) / "sessions.sqlite3", str(app.config["SECRET_KEY"])
    )

    from .routes import web

    app.register_blueprint(web)

    @app.before_request
    def enforce_csrf() -> Any:
        if request.method not in {"POST", "PUT", "PATCH", "DELETE"}:
            return None
        expected = session.get("_csrf_token", "")
        supplied = request.headers.get("X-CSRFToken") or request.form.get("_csrf_token", "")
        if not expected or not supplied or not hmac.compare_digest(expected, supplied):
            from flask import jsonify

            if request.path.startswith("/api/") or request.accept_mimetypes.best == "application/json":
                return jsonify(error="Your session security token expired. Refresh the page and try again."), 400
            abort(400, description="Your session security token expired. Refresh the page and try again.")
        return None

    @app.context_processor
    def inject_template_helpers() -> dict[str, Any]:
        def csrf_token() -> str:
            token = session.get("_csrf_token")
            if not token:
                token = secrets.token_urlsafe(32)
                session["_csrf_token"] = token
            return token

        return {"csrf_token": csrf_token, "current_user": session.get("user")}

    @app.get("/health")
    def health() -> tuple[dict[str, str], int]:
        return {"status": "ok", "application": "MediTrack"}, 200

    @app.get("/manus-routes.json")
    def route_manifest() -> dict[str, Any]:
        return {
            "routes": [
                {"path": "/", "title": "MediTrack sign in"},
                {"path": "/dashboard", "title": "Medicine cabinet"},
                {"path": "/medicines/:medicine_id", "title": "Medicine record"},
                {"path": "/medicines/:medicine_id/edit", "title": "Edit medicine"},
            ]
        }

    @app.errorhandler(413)
    def too_large(_: Any) -> tuple[Any, int]:
        from flask import jsonify, render_template

        message = "The upload request is too large. Each image must be 8 MB or smaller, with up to 10 images per batch."
        if request.path.startswith("/api/") or request.accept_mimetypes.best == "application/json":
            return jsonify(error=message), 413
        return render_template("error.html", message=message), 413

    return app
