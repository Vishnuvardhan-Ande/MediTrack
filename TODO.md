# MediTrack Phase 1 — Outcome checklist

## Supabase-backed account registration, login, and isolation
- User registration and login use Supabase Auth.
- Session handling is secure.
- Each user can access only their own medicine records.
- Uploaded files are validated, and Gemini, database, and authentication errors are handled clearly.

## Medicine image upload and previews
- JPG, JPEG, and PNG package images are supported.
- Multiple medicine images can be uploaded together.
- Image previews are shown before processing.
- Each image is sent to Google Gemini only when the signed-in user requests AI extraction.
- The original image is stored in private Supabase Storage only after explicit confirmation and save.

## Gemini image extraction without fabricated data
- Send the validated package image to a Gemini model that supports image input and structured output.
- Extract the medicine name, expiry date (EXP), manufacturing date (MFG), and batch number when clearly visible.
- Ask Gemini to transcribe visible text rather than infer missing information.
- Leave missing, obscured, illegible, conflicting, or ambiguous fields blank for manual review.
- Normalize only unambiguous printed dates, preserve month-only precision, and reject ambiguous numeric day/month dates.
- Keep manual entry available when AI extraction fails or leaves a required field blank.

## Explicit verification before saving
- After AI extraction, display the original uploaded medicine image, extracted medicine name, expiry date, manufacturing date (if available), and batch number (if available).
- Display this message exactly: “Please verify whether the extracted medicine information and expiry date match the information printed on your physical medicine packaging.”
- Provide editable fields and the actions **Confirm and Save** and **Edit Information**.
- Users must explicitly verify the information before it is saved to Supabase.

## Personal medicine dashboard and record management
- Display saved medicines with their names, expiry dates, and images.
- Show expiry status: Expired, Expiring Soon (within 30 days), or Safe.
- Support viewing, editing, deleting, and searching medicine records.
- Ensure all records are user-specific.

## Responsive application and operational configuration
- Flask backend with modular routes and utility functions.
- HTML, CSS, JavaScript, and Bootstrap frontend.
- Supabase PostgreSQL for medicine records, Supabase Auth for authentication, and Supabase Storage for private images.
- Google Gemini image extraction uses a protected server-side API key; the key is never exposed to the browser.
- Validate uploaded images and handle Gemini, database, and authentication errors.
- Keep the responsive application clean and user-friendly.
- Implement Phase 1 only. Do not implement email notifications, expiry reminders, background schedulers, automated notification systems, or deployment configuration.
