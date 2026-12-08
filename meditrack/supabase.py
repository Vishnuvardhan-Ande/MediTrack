"""Small, explicit Supabase Auth, PostgREST, and private Storage client."""

from __future__ import annotations

from typing import Any
from urllib.parse import quote

import requests
from flask import current_app


class SupabaseNotConfigured(RuntimeError):
    pass


class SupabaseError(RuntimeError):
    def __init__(self, message: str, status_code: int | None = None):
        super().__init__(message)
        self.status_code = status_code


def _base() -> tuple[str, str]:
    url = current_app.config.get("SUPABASE_URL", "").strip().rstrip("/")
    key = current_app.config.get("SUPABASE_ANON_KEY", "").strip()
    if not url or not key:
        raise SupabaseNotConfigured(
            "Supabase is not connected yet. Configure SUPABASE_URL and SUPABASE_ANON_KEY in the project's protected environment settings."
        )
    return url, key


def _message(response: requests.Response) -> str:
    try:
        payload = response.json()
    except ValueError:
        payload = {}
    if isinstance(payload, dict):
        for key in ("msg", "message", "error_description", "error"):
            value = payload.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()[:320]
    return f"Supabase returned HTTP {response.status_code}. Check the project configuration and try again."


def _request(
    method: str,
    path: str,
    *,
    token: str | None = None,
    json_body: Any = None,
    data: bytes | None = None,
    content_type: str | None = None,
    params: dict[str, str] | None = None,
    prefer: str | None = None,
) -> Any:
    url, anon_key = _base()
    headers = {"apikey": anon_key, "Accept": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    else:
        headers["Authorization"] = f"Bearer {anon_key}"
    if json_body is not None:
        headers["Content-Type"] = "application/json"
    if content_type:
        headers["Content-Type"] = content_type
    if prefer:
        headers["Prefer"] = prefer
    try:
        response = requests.request(
            method,
            f"{url}{path}",
            headers=headers,
            params=params,
            json=json_body,
            data=data,
            timeout=(5, 25),
        )
    except requests.RequestException as exc:
        raise SupabaseError("Could not connect to Supabase. Check the project URL and network, then try again.") from exc
    if not response.ok:
        raise SupabaseError(_message(response), response.status_code)
    if response.status_code == 204 or not response.content:
        return None
    try:
        return response.json()
    except ValueError:
        return response.content


def auth_signup(email: str, password: str) -> dict[str, Any]:
    result = _request("POST", "/auth/v1/signup", json_body={"email": email, "password": password})
    return result if isinstance(result, dict) else {}


def auth_login(email: str, password: str) -> dict[str, Any]:
    result = _request(
        "POST",
        "/auth/v1/token",
        params={"grant_type": "password"},
        json_body={"email": email, "password": password},
    )
    return result if isinstance(result, dict) else {}


def auth_refresh(refresh_token: str) -> dict[str, Any]:
    result = _request(
        "POST",
        "/auth/v1/token",
        params={"grant_type": "refresh_token"},
        json_body={"refresh_token": refresh_token},
    )
    return result if isinstance(result, dict) else {}


def auth_logout(token: str) -> None:
    try:
        _request("POST", "/auth/v1/logout", token=token)
    except SupabaseError:
        # Local session is still cleared by the route when the provider is unavailable.
        return


def _user_path(user_id: str, record_id: str | None = None) -> dict[str, str]:
    params = {"select": "*", "user_id": f"eq.{user_id}"}
    if record_id:
        params["id"] = f"eq.{record_id}"
    return params


def list_medicines(user_id: str, token: str) -> list[dict[str, Any]]:
    result = _request(
        "GET",
        "/rest/v1/medicines",
        token=token,
        params={**_user_path(user_id), "order": "created_at.desc"},
    )
    return result if isinstance(result, list) else []


def get_medicine(user_id: str, record_id: str, token: str) -> dict[str, Any] | None:
    result = _request(
        "GET",
        "/rest/v1/medicines",
        token=token,
        params=_user_path(user_id, record_id),
    )
    return result[0] if isinstance(result, list) and result else None


def insert_medicine(record: dict[str, Any], token: str) -> dict[str, Any]:
    result = _request(
        "POST",
        "/rest/v1/medicines",
        token=token,
        json_body=record,
        prefer="return=representation",
    )
    if not isinstance(result, list) or not result:
        raise SupabaseError("Supabase did not return the saved medicine record.")
    return result[0]


def update_medicine(user_id: str, record_id: str, changes: dict[str, Any], token: str) -> dict[str, Any] | None:
    result = _request(
        "PATCH",
        "/rest/v1/medicines",
        token=token,
        params=_user_path(user_id, record_id),
        json_body=changes,
        prefer="return=representation",
    )
    return result[0] if isinstance(result, list) and result else None


def delete_medicine(user_id: str, record_id: str, token: str) -> None:
    _request(
        "DELETE",
        "/rest/v1/medicines",
        token=token,
        params=_user_path(user_id, record_id),
    )


def upload_image(object_path: str, content: bytes, mime_type: str, token: str) -> None:
    _, _ = _base()
    safe_path = quote(object_path, safe="/")
    _request(
        "POST",
        f"/storage/v1/object/{current_app.config['SUPABASE_STORAGE_BUCKET']}/{safe_path}",
        token=token,
        data=content,
        content_type=mime_type,
    )


def delete_image(object_path: str, token: str) -> None:
    _, _ = _base()
    safe_path = quote(object_path, safe="/")
    _request(
        "DELETE",
        f"/storage/v1/object/{current_app.config['SUPABASE_STORAGE_BUCKET']}/{safe_path}",
        token=token,
    )


def signed_image_url(object_path: str, token: str) -> str:
    base_url, _ = _base()
    safe_path = quote(object_path, safe="/")
    result = _request(
        "POST",
        f"/storage/v1/object/sign/{current_app.config['SUPABASE_STORAGE_BUCKET']}/{safe_path}",
        token=token,
        json_body={"expiresIn": 3600},
    )
    signed = result.get("signedURL") if isinstance(result, dict) else None
    if not signed:
        raise SupabaseError("Supabase did not return a temporary image link.")
    if signed.startswith("http://") or signed.startswith("https://"):
        return signed
    if signed.startswith("/storage/v1/"):
        return f"{base_url}{signed}"
    return f"{base_url}/storage/v1{signed if signed.startswith('/') else '/' + signed}"
