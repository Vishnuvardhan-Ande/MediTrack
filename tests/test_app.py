from __future__ import annotations

import io
import json
import tempfile
import unittest
from datetime import date
from unittest.mock import Mock, patch

from PIL import Image

from meditrack import create_app
from meditrack.ai_extraction import GeminiExtractionError, extract_medicine_info, normalize_extracted_fields
from meditrack.dates import expiry_status, normalize_date, normalize_user_date


class MediTrackTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory(prefix="meditrack-test-")
        self.app = create_app(
            {
                "TESTING": True,
                "SECRET_KEY": "test-session-secret-long-enough-to-use",
                "SUPABASE_URL": "",
                "SUPABASE_ANON_KEY": "",
                "GEMINI_API_KEY": "",
                "SESSION_COOKIE_SECURE": True,
                "TEST_INSTANCE_PATH": self.temp.name,
            }
        )
        self.client = self.app.test_client()

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_health_endpoint(self) -> None:
        response = self.client.get("/health")
        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertIsInstance(payload, dict)
        self.assertEqual(payload["status"], "ok")

    def test_route_manifest_is_real_json(self) -> None:
        response = self.client.get("/manus-routes.json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.mimetype, "application/json")
        payload = response.get_json()
        self.assertIsInstance(payload, dict)
        self.assertTrue(any(route["path"] == "/medicines/:medicine_id" for route in payload["routes"]))

    def test_request_limit_accepts_maximum_advertised_image_batch(self) -> None:
        max_batch_bytes = self.app.config["MAX_IMAGE_BYTES"] * self.app.config["MAX_IMAGE_FILES"]
        self.assertGreaterEqual(self.app.config["MAX_CONTENT_LENGTH"], max_batch_bytes)

    def test_anonymous_session_cookie_is_opaque_and_secure(self) -> None:
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        cookie = response.headers.get("Set-Cookie", "")
        self.assertRegex(cookie, r"meditrack_sid=[A-Za-z0-9_-]{40,}")
        self.assertIn("HttpOnly", cookie)
        self.assertIn("Secure", cookie)
        self.assertIn("SameSite=None", cookie)
        self.assertNotIn("access_token", cookie)
        self.assertIn("Supabase needs connecting", response.get_data(as_text=True))

    def test_state_changing_post_without_csrf_token_is_rejected(self) -> None:
        response = self.client.post("/login", data={"email": "a@example.com", "password": "test-password"})
        self.assertEqual(response.status_code, 400)
        self.assertIn("session security token", response.get_data(as_text=True))

    def test_unconfirmed_medicine_cannot_be_saved(self) -> None:
        with self.client.session_transaction(base_url="https://localhost") as user_session:
            user_session["_csrf_token"] = "test-csrf-token"
            user_session["user"] = {"id": "b852b5a8-b991-4b52-9929-389f4ddc64e0", "email": "test@example.com"}
            user_session["access_token"] = "test-access-token"
        response = self.client.post(
            "/medicines",
            base_url="https://localhost",
            headers={"X-CSRFToken": "test-csrf-token", "Accept": "application/json"},
            data={"name": "Test medicine", "expiry_date": "2028-04"},
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("checked against the physical packaging", response.get_json()["error"])

    def test_authenticated_dashboard_uses_the_current_user_scope(self) -> None:
        user_id = "b852b5a8-b991-4b52-9929-389f4ddc64e0"
        with self.client.session_transaction(base_url="https://localhost") as user_session:
            user_session["_csrf_token"] = "test-csrf-token"
            user_session["user"] = {"id": user_id, "email": "test@example.com"}
            user_session["access_token"] = "test-access-token"
        with patch("meditrack.routes.supabase.list_medicines", return_value=[]) as list_medicines:
            response = self.client.get("/dashboard", base_url="https://localhost")
        self.assertEqual(response.status_code, 200)
        self.assertIn("Your first note starts here", response.get_data(as_text=True))
        self.assertIn("Google Gemini", response.get_data(as_text=True))
        list_medicines.assert_called_once_with(user_id, "test-access-token")

    def test_date_normalization_preserves_precision_and_rejects_ambiguity(self) -> None:
        self.assertEqual(normalize_date("03/2028"), "2028-03")
        self.assertEqual(normalize_date("Mar 27"), "2027-03")
        self.assertEqual(normalize_date("18-Mar-2028"), "2028-03-18")
        self.assertIsNone(normalize_date("04/05/2028"))
        self.assertIsNone(normalize_date("04/05/28"))
        self.assertEqual(normalize_date("18/03/28"), "2028-03-18")
        self.assertEqual(normalize_user_date("2028-03"), "2028-03")

    def test_gemini_fields_normalize_only_clear_dates_and_leave_missing_values_blank(self) -> None:
        fields = normalize_extracted_fields(
            {
                "medicine_name": "Paracetamol Tablets",
                "expiry_date": "03/2028",
                "manufacturing_date": "04/05/2028",
                "batch_number": "B82K1",
            }
        )
        self.assertEqual(fields["medicine_name"], "Paracetamol Tablets")
        self.assertEqual(fields["expiry_date"], "2028-03")
        self.assertEqual(fields["manufacturing_date"], "")
        self.assertEqual(fields["batch_number"], "B82K1")
        self.assertIn("ambiguous", fields["quality_warning"])

        missing = normalize_extracted_fields({"medicine_name": "", "expiry_date": "", "manufacturing_date": "", "batch_number": ""})
        self.assertEqual(missing["medicine_name"], "")
        self.assertEqual(missing["expiry_date"], "")
        self.assertTrue(missing["quality_warning"])

    def test_gemini_call_sends_the_image_and_requests_structured_fields(self) -> None:
        image_bytes = b"small-package-image"
        output = {
            "medicine_name": "Paracetamol Tablets IP",
            "expiry_date": "03/2028",
            "manufacturing_date": "03/2026",
            "batch_number": "B82K1",
        }
        response = Mock(status_code=200)
        response.json.return_value = {"candidates": [{"content": {"parts": [{"text": json.dumps(output)}]}}]}
        self.app.config["GEMINI_API_KEY"] = "test-gemini-key"
        with self.app.app_context(), patch("meditrack.ai_extraction.requests.post", return_value=response) as post:
            fields = extract_medicine_info(image_bytes, "image/png")

        self.assertEqual(fields["expiry_date"], "2028-03")
        self.assertEqual(fields["manufacturing_date"], "2026-03")
        self.assertIsNone(fields["quality_warning"])
        args, kwargs = post.call_args
        self.assertIn("/models/gemini-3.5-flash:generateContent", args[0])
        self.assertEqual(kwargs["headers"]["x-goog-api-key"], "test-gemini-key")
        self.assertEqual(kwargs["timeout"], (5, 60))
        parts = kwargs["json"]["contents"][0]["parts"]
        self.assertIn("only information that is clearly visible", parts[0]["text"])
        self.assertEqual(parts[1]["inlineData"]["mimeType"], "image/png")
        self.assertEqual(parts[1]["inlineData"]["data"], "c21hbGwtcGFja2FnZS1pbWFnZQ==")
        self.assertEqual(kwargs["json"]["generationConfig"]["responseMimeType"], "application/json")
        self.assertEqual(kwargs["json"]["generationConfig"]["responseSchema"]["required"], ["medicine_name", "expiry_date", "manufacturing_date", "batch_number"])

    def test_gemini_missing_key_fails_without_making_a_request(self) -> None:
        self.app.config["GEMINI_API_KEY"] = ""
        with self.app.app_context(), patch("meditrack.ai_extraction.requests.post") as post:
            with self.assertRaisesRegex(GeminiExtractionError, "GEMINI_API_KEY"):
                extract_medicine_info(b"image", "image/png")
        post.assert_not_called()

    def test_authenticated_extract_route_passes_validated_image_to_gemini(self) -> None:
        with self.client.session_transaction(base_url="https://localhost") as user_session:
            user_session["_csrf_token"] = "test-csrf-token"
            user_session["user"] = {"id": "b852b5a8-b991-4b52-9929-389f4ddc64e0", "email": "test@example.com"}
            user_session["access_token"] = "test-access-token"
        image = Image.new("RGB", (32, 32), "white")
        image_buffer = io.BytesIO()
        image.save(image_buffer, format="PNG")
        image_bytes = image_buffer.getvalue()
        expected_fields = normalize_extracted_fields(
            {"medicine_name": "Paracetamol", "expiry_date": "03/2028", "manufacturing_date": "", "batch_number": ""}
        )
        with patch("meditrack.routes.extract_medicine_info", return_value=expected_fields) as extract:
            response = self.client.post(
                "/api/extract",
                base_url="https://localhost",
                headers={"X-CSRFToken": "test-csrf-token", "Accept": "application/json"},
                data={"files": (io.BytesIO(image_bytes), "package.png")},
                content_type="multipart/form-data",
            )
        self.assertEqual(response.status_code, 200)
        result = response.get_json()["results"][0]
        self.assertEqual(result["fields"]["medicine_name"], "Paracetamol")
        self.assertIsNone(result["error"])
        extract.assert_called_once_with(image_bytes, "image/png")

    def test_expiry_status_uses_month_end_for_month_only_dates(self) -> None:
        self.assertEqual(expiry_status("2028-04", today=date(2028, 3, 1)), "safe")
        self.assertEqual(expiry_status("2028-04", today=date(2028, 4, 10)), "expiring")
        self.assertEqual(expiry_status("2028-04", today=date(2028, 5, 1)), "expired")


if __name__ == "__main__":
    unittest.main()
