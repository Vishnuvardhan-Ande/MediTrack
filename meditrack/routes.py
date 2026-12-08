"""HTTP routes for Supabase Auth and the verified medicine inventory workflow."""

from __future__ import annotations

import logging
import secrets
import uuid
from datetime import datetime, timezone
from functools import wraps
from pathlib import Path
from typing import Any, Callable

from flask import (
    Blueprint,
    current_app,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from PIL import Image, UnidentifiedImageError

from .dates import expiry_status, normalize_user_date
from .ai_extraction import GeminiExtractionError, empty_extraction_fields, extract_medicine_info
from . import supabase

web = Blueprint("web", __name__)
logger = logging.getLogger(__name__)
MIME_TYPES = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png"}


def _is_json_request() -> bool:
    return request.path.startswith("/api/") or "application/json" in request.headers.get("Accept", "")


def login_required(view: Callable[..., Any]) -> Callable[..., Any]:
    @wraps(view)
    def wrapped(*args: Any, **kwargs: Any) -> Any:
        if not session.get("user", {}).get("id"):
            if _is_json_request():
                return jsonify(error="Your session has expired. Sign in to continue."), 401
            flash("Sign in to view your medicine cabinet.", "info")
            return redirect(url_for("web.index"))
        return view(*args, **kwargs)

    return wrapped


def _supabase_ready() -> bool:
    return bool(current_app.config.get("SUPABASE_URL") and current_app.config.get("SUPABASE_ANON_KEY"))


def _user() -> dict[str, str]:
    return session.get("user", {})


def _access_token() -> str:
    token = session.get("access_token")
    if not token:
        raise supabase.SupabaseError("Your session has expired. Please sign in again.", 401)
    return token


def _with_refresh(operation: Callable[[str], Any]) -> Any:
    """Refresh expired Supabase access tokens once, then retry the user-scoped call."""
    try:
        return operation(_access_token())
    except supabase.SupabaseError as exc:
        if exc.status_code != 401 or not session.get("refresh_token"):
            raise
        renewed = supabase.auth_refresh(session["refresh_token"])
        if not renewed.get("access_token"):
            session.clear()
            raise supabase.SupabaseError("Your sign-in expired. Please sign in again.", 401) from exc
        session["access_token"] = renewed["access_token"]
        session["refresh_token"] = renewed.get("refresh_token", session["refresh_token"])
        return operation(session["access_token"])


def _auth_error_message(exc: Exception) -> str:
    if isinstance(exc, supabase.SupabaseNotConfigured):
        return "Supabase is not connected. Add the required protected project settings, then refresh this page."
    if isinstance(exc, supabase.SupabaseError):
        return str(exc)
    if isinstance(exc, ValueError):
        return str(exc)
    return "The request could not be completed. Please try again."


def _valid_image(upload: Any) -> tuple[bytes, str, str]:
    if not upload or not upload.filename:
        raise ValueError("Choose a JPG, JPEG, or PNG medicine image.")
    extension = Path(upload.filename).suffix.lower()
    mime = MIME_TYPES.get(extension)
    if not mime:
        raise ValueError("Only JPG, JPEG, and PNG images are supported.")
    content = upload.read(current_app.config["MAX_IMAGE_BYTES"] + 1)
    upload.stream.seek(0)
    if not content:
        raise ValueError("The selected image is empty.")
    if len(content) > current_app.config["MAX_IMAGE_BYTES"]:
        raise ValueError("Each image must be 8 MB or smaller.")
    try:
        with Image.open(__import__("io").BytesIO(content)) as image:
            if image.format not in {"JPEG", "PNG"}:
                raise ValueError("The file contents do not match a JPG, JPEG, or PNG image.")
            expected_format = "JPEG" if extension in {".jpg", ".jpeg"} else "PNG"
            if image.format != expected_format:
                raise ValueError("The file extension does not match the image contents.")
            image.verify()
    except (UnidentifiedImageError, OSError) as exc:
        raise ValueError("This file is not a readable JPG, JPEG, or PNG image.") from exc
    return content, mime, extension


def _get_owned_medicine(medicine_id: str) -> dict[str, Any] | None:
    try:
        record_id = str(uuid.UUID(medicine_id))
    except (ValueError, AttributeError):
        return None
    return _with_refresh(lambda token: supabase.get_medicine(_user()["id"], record_id, token))


def _decorate_image(record: dict[str, Any]) -> dict[str, Any]:
    record = dict(record)
    record["status"] = expiry_status(record.get("expiry_date"))
    record["image_url"] = None
    if record.get("image_path"):
        try:
            record["image_url"] = _with_refresh(
                lambda token: supabase.signed_image_url(record["image_path"], token)
            )
        except supabase.SupabaseError as exc:
            logger.warning("Could not create a temporary image URL (HTTP %s).", exc.status_code)
    return record


def _record_error(exc: Exception, *, json_response: bool) -> Any:
    message = _auth_error_message(exc)
    if json_response:
        code = getattr(exc, "status_code", None)
        status = code if code in {400, 401, 403, 404, 409, 413, 422} else 400
        return jsonify(error=message), status
    flash(message, "error")
    return redirect(request.referrer or url_for("web.dashboard"))


@web.get("/")
def index() -> Any:
    if _user().get("id"):
        return redirect(url_for("web.dashboard"))
    return render_template("auth.html", supabase_ready=_supabase_ready())


@web.post("/login")
def login() -> Any:
    email = request.form.get("email", "").strip().lower()
    password = request.form.get("password", "")
    if not _supabase_ready():
        flash("Supabase is not connected yet. Configure the protected settings, then try again.", "error")
        return redirect(url_for("web.index"))
    if not email or not password:
        flash("Enter your email and password.", "error")
        return redirect(url_for("web.index"))
    try:
        result = supabase.auth_login(email, password)
        user = result.get("user") or {}
        if not result.get("access_token") or not user.get("id"):
            flash("Supabase did not return a signed-in session. Check your email confirmation settings.", "error")
            return redirect(url_for("web.index"))
        session.clear()
        if hasattr(session, "sid"):
            setattr(session, "sid", secrets.token_urlsafe(32))
        session.permanent = True
        session["user"] = {"id": str(user["id"]), "email": user.get("email", email)}
        session["access_token"] = result["access_token"]
        session["refresh_token"] = result.get("refresh_token", "")
        return redirect(url_for("web.dashboard"))
    except (supabase.SupabaseError, supabase.SupabaseNotConfigured) as exc:
        flash(_auth_error_message(exc), "error")
        return redirect(url_for("web.index"))


@web.post("/signup")
def signup() -> Any:
    email = request.form.get("email", "").strip().lower()
    password = request.form.get("password", "")
    if not _supabase_ready():
        flash("Supabase is not connected yet. Configure the protected settings, then try again.", "error")
        return redirect(url_for("web.index"))
    if not email or len(password) < 8:
        flash("Enter a valid email and a password of at least 8 characters.", "error")
        return redirect(url_for("web.index"))
    try:
        result = supabase.auth_signup(email, password)
        if result.get("access_token") and result.get("user", {}).get("id"):
            user = result["user"]
            session.clear()
            if hasattr(session, "sid"):
                setattr(session, "sid", secrets.token_urlsafe(32))
            session.permanent = True
            session["user"] = {"id": str(user["id"]), "email": user.get("email", email)}
            session["access_token"] = result["access_token"]
            session["refresh_token"] = result.get("refresh_token", "")
            return redirect(url_for("web.dashboard"))
        flash("Account created. Check your inbox to confirm your email, then sign in.", "success")
        return redirect(url_for("web.index"))
    except (supabase.SupabaseError, supabase.SupabaseNotConfigured) as exc:
        flash(_auth_error_message(exc), "error")
        return redirect(url_for("web.index"))


@web.post("/logout")
@login_required
def logout() -> Any:
    try:
        _with_refresh(supabase.auth_logout)
    except supabase.SupabaseError:
        pass
    session.clear()
    flash("You are signed out.", "info")
    return redirect(url_for("web.index"))


@web.get("/dashboard")
@login_required
def dashboard() -> Any:
    try:
        records = _with_refresh(lambda token: supabase.list_medicines(_user()["id"], token))
        decorated = [_decorate_image(record) for record in records]
        query = request.args.get("q", "").strip()
        visible = decorated
        if query:
            needle = query.casefold()
            visible = [
                record
                for record in decorated
                if any(needle in str(record.get(field) or "").casefold() for field in ("name", "batch_number", "expiry_date", "manufacturing_date"))
            ]
        counts = {
            "all": len(decorated),
            "expired": sum(record["status"] == "expired" for record in decorated),
            "expiring": sum(record["status"] == "expiring" for record in decorated),
        }
        return render_template("dashboard.html", medicines=visible, counts=counts, q=query)
    except (supabase.SupabaseError, supabase.SupabaseNotConfigured) as exc:
        return render_template("error.html", message=_auth_error_message(exc)), 503


@web.post("/api/extract")
@login_required
def extract_upload() -> Any:
    files = request.files.getlist("files")
    if not files:
        return jsonify(error="Choose at least one medicine image."), 400
    if len(files) > current_app.config["MAX_IMAGE_FILES"]:
        return jsonify(error=f"Choose no more than {current_app.config['MAX_IMAGE_FILES']} images at a time."), 400
    results: list[dict[str, Any]] = []
    for index, upload in enumerate(files):
        try:
            content, mime_type, _ = _valid_image(upload)
            fields = extract_medicine_info(content, mime_type)
            results.append({"index": index, "filename": upload.filename, "fields": fields, "error": None})
        except GeminiExtractionError as exc:
            results.append({"index": index, "filename": upload.filename, "fields": empty_extraction_fields(), "error": str(exc)})
            if exc.stop_batch:
                for pending_index, pending in enumerate(files[index + 1 :], start=index + 1):
                    results.append({
                        "index": pending_index,
                        "filename": pending.filename,
                        "fields": empty_extraction_fields(),
                        "error": str(exc),
                    })
                break
        except ValueError as exc:
            results.append({"index": index, "filename": upload.filename, "fields": {}, "error": str(exc)})
    return jsonify(results=results)


@web.post("/medicines")
@login_required
def create_medicine() -> Any:
    is_json = _is_json_request()
    if request.form.get("verification_confirmed") != "yes":
        return _record_error(ValueError("Confirm that you checked against the physical packaging before saving."), json_response=is_json)
    name = request.form.get("name", "").strip()
    batch = request.form.get("batch_number", "").strip()
    if not name or len(name) > 160:
        return _record_error(ValueError("Medicine name is required and must be no more than 160 characters."), json_response=is_json)
    try:
        expiry = normalize_user_date(request.form.get("expiry_date"))
        manufacturing = normalize_user_date(request.form.get("manufacturing_date"))
    except ValueError as exc:
        return _record_error(exc, json_response=is_json)
    if not expiry:
        return _record_error(ValueError("Expiry date is required. Enter the date printed on the packaging."), json_response=is_json)
    if len(batch) > 80:
        return _record_error(ValueError("Batch number must be no more than 80 characters."), json_response=is_json)
    try:
        content, mime, extension = _valid_image(request.files.get("image"))
        user_id = _user()["id"]
        token = _access_token()
        object_path = f"{user_id}/{uuid.uuid4().hex}{extension}"
        supabase.upload_image(object_path, content, mime, token)
        record = {
            "user_id": user_id,
            "name": name,
            "expiry_date": expiry,
            "manufacturing_date": manufacturing,
            "batch_number": batch or None,
            "image_path": object_path,
            "verification_confirmed": True,
            "verified_at": datetime.now(timezone.utc).isoformat(),
        }
        try:
            saved = _with_refresh(lambda refreshed: supabase.insert_medicine(record, refreshed))
        except Exception:
            try:
                _with_refresh(lambda refreshed: supabase.delete_image(object_path, refreshed))
            except Exception:
                logger.warning("An uploaded image could not be removed after a failed medicine insert.")
            raise
        return jsonify(
            success=True,
            id=saved["id"],
            name=saved.get("name", name),
            detail_url=url_for("web.medicine_detail", medicine_id=saved["id"]),
        ), 201
    except (ValueError, supabase.SupabaseError, supabase.SupabaseNotConfigured) as exc:
        return _record_error(exc, json_response=is_json)


@web.get("/medicines/<medicine_id>")
@login_required
def medicine_detail(medicine_id: str) -> Any:
    try:
        record = _get_owned_medicine(medicine_id)
        if not record:
            return render_template("error.html", message="That medicine record was not found in your cabinet."), 404
        return render_template("detail.html", medicine=_decorate_image(record))
    except (supabase.SupabaseError, supabase.SupabaseNotConfigured) as exc:
        return render_template("error.html", message=_auth_error_message(exc)), 503


@web.route("/medicines/<medicine_id>/edit", methods=["GET", "POST"])
@login_required
def medicine_edit(medicine_id: str) -> Any:
    try:
        record = _get_owned_medicine(medicine_id)
        if not record:
            return render_template("error.html", message="That medicine record was not found in your cabinet."), 404
        if request.method == "GET":
            return render_template("edit.html", medicine=record)
        if request.form.get("verification_confirmed") != "yes":
            flash("Confirm that you checked the updated information against the physical packaging.", "error")
            return redirect(url_for("web.medicine_edit", medicine_id=medicine_id))
        name = request.form.get("name", "").strip()
        batch = request.form.get("batch_number", "").strip()
        if not name or len(name) > 160 or len(batch) > 80:
            raise ValueError("Medicine name is required (up to 160 characters) and batch number must be 80 characters or fewer.")
        expiry = normalize_user_date(request.form.get("expiry_date"))
        manufacturing = normalize_user_date(request.form.get("manufacturing_date"))
        if not expiry:
            raise ValueError("Expiry date is required.")
        changes = {
            "name": name,
            "expiry_date": expiry,
            "manufacturing_date": manufacturing,
            "batch_number": batch or None,
            "verification_confirmed": True,
            "verified_at": datetime.now(timezone.utc).isoformat(),
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }
        updated = _with_refresh(lambda token: supabase.update_medicine(_user()["id"], medicine_id, changes, token))
        if not updated:
            return render_template("error.html", message="That medicine record was not found in your cabinet."), 404
        flash("Medicine information updated after verification.", "success")
        return redirect(url_for("web.medicine_detail", medicine_id=medicine_id))
    except ValueError as exc:
        flash(str(exc), "error")
        return redirect(url_for("web.medicine_edit", medicine_id=medicine_id))
    except (supabase.SupabaseError, supabase.SupabaseNotConfigured) as exc:
        return render_template("error.html", message=_auth_error_message(exc)), 503


@web.post("/medicines/<medicine_id>/delete")
@login_required
def medicine_delete(medicine_id: str) -> Any:
    try:
        record = _get_owned_medicine(medicine_id)
        if not record:
            return render_template("error.html", message="That medicine record was not found in your cabinet."), 404
        _with_refresh(lambda token: supabase.delete_medicine(_user()["id"], medicine_id, token))
        if record.get("image_path"):
            try:
                _with_refresh(lambda token: supabase.delete_image(record["image_path"], token))
            except supabase.SupabaseError:
                logger.warning("A deleted medicine image could not be removed from private Storage.")
        flash("Medicine removed from your cabinet.", "success")
        return redirect(url_for("web.dashboard"))
    except (supabase.SupabaseError, supabase.SupabaseNotConfigured) as exc:
        return render_template("error.html", message=_auth_error_message(exc)), 503
