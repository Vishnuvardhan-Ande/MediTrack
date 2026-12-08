# MediTrack — Phase 1

MediTrack is a Flask medicine-expiry tracker. It uses Supabase Auth for accounts, a private Supabase Storage bucket for verified package images, and a row-level-secured Supabase PostgreSQL table for verified medicine records. Google Gemini reads package photos and suggests clearly visible fields. Every suggestion remains subject to user review, and **explicit verification is required before a record can be saved**. No reminders, background jobs, or notifications are included.

## Supabase project setup

1. Create or choose a Supabase project. In **Project Settings → API**, copy its project URL and the **anon/public** key. Do not use or share the `service_role` key; it is not needed.
2. In Supabase **SQL Editor**, run the complete [`schema.sql`](schema.sql). It creates the medicines table, confirmation checks, per-user row-level security, a private image bucket, and policies that restrict each user's objects to their own UUID folder.
3. In the Webdev project's protected environment settings, supply `SUPABASE_URL`, `SUPABASE_ANON_KEY`, `FLASK_SECRET_KEY`, and `GEMINI_API_KEY`. The Gemini key is used only by the Flask server and is never sent to the browser. For local development, set the same values in an ignored `.env` file or the process environment.
4. Supabase **Authentication → Providers → Email** controls whether new accounts require email confirmation. When enabled, the app tells a newly registered user to check their inbox. Configure the provider's allowed redirect URLs as appropriate for your own Supabase project and preview origin.
5. The default AI model is `gemini-3.5-flash`; optionally set `GEMINI_MODEL` to another Gemini model enabled for your API key and supporting image input.

The connected Supabase project and SQL policy setup are required for registration, sign-in, and saving records. The app deliberately shows a configuration notice instead of demo data or fake accounts until Supabase is configured. Gemini API requests are made using the configured Google AI Studio key and may be subject to Google's quotas and billing.

## Gemini extraction and date handling

When the signed-in user chooses **Extract with AI**, each validated JPEG or PNG package image is sent from the server to Google Gemini using image input and a structured response schema. The model is instructed to transcribe only clearly visible text, not to infer details from medical knowledge, and to return blank values when a field is missing, obscured, or unclear. MediTrack validates the returned fields and normalizes only unambiguous dates. Ambiguous numeric full dates such as `04/05/2028` or `04/05/28` are left blank; an unambiguous date such as `18/03/28` may normalize. Month-precision dates remain `YYYY-MM`; day precision remains `YYYY-MM-DD`.

The original image and suggested fields are shown for review. The user can edit the fields or enter them manually, and must explicitly check the packaging before saving. Photos are sent to Google for extraction at the user's request, but are uploaded to private Supabase Storage only after **Confirm and Save**. A Gemini or database error is shown rather than being represented as a successful extraction or save. Month-only expiration is treated as valid through the final day of that month for the 30-day dashboard status calculation.

## Local development

```bash
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
python app.py
```

The Flask server listens on `0.0.0.0:$PORT` (default 3000). For local plain-HTTP testing only, set `SESSION_COOKIE_SECURE=false`; keep secure cookies enabled behind public HTTPS/Preview.

## Security notes

- Supabase calls use the logged-in user's access token, never a service-role credential.
- All PostgREST reads, edits, and deletes are explicitly filtered by the authenticated user ID, with RLS as the database boundary.
- Private images are saved under `<auth-user-id>/<random-name>` and served via short-lived signed URLs.
- The Gemini API key is stored in protected server settings and sent only in the server-to-server authorization header. Package photos are not sent to Google until the user explicitly requests AI extraction.
- Passwords are sent only to Supabase Auth over HTTPS. CSRF validation protects state-changing Flask routes.
- Session cookies are `HttpOnly`, `Secure`, and `SameSite=None` for the cross-site HTTPS Preview iframe. The cookie holds an opaque session ID; provider tokens are stored server-side.
