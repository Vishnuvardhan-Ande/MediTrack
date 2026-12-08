# MediTrack – AI-Powered Medicine Management System

MediTrack is an AI-powered medicine management web application designed to simplify medicine tracking and help users monitor expiry dates. It uses **Google Gemini AI** to extract medicine information from uploaded package images, reducing manual data entry while allowing users to review and correct the extracted details before saving.

## Features

- **AI-Powered Medicine Extraction:** Uses Google Gemini AI to identify medicine information from uploaded images.
- **Medicine Details Recognition:** Extracts medicine name, manufacturing date, expiry date, and batch number.
- **Manual Verification:** Allows users to review, edit, and confirm extracted information before saving.
- **Medicine Management:** Add, view, edit, and delete medicine records.
- **Expiry Tracking:** Calculates and displays medicine expiry information.
- **Cloud Database:** Stores medicine records using Supabase.
- **Image Upload:** Supports uploading medicine package images for information extraction.
- **User-Friendly Interface:** Provides a simple dashboard for managing medicine information.

## Technology Stack

| Category | Technologies |
|---|---|
| Backend | Python, Flask |
| Frontend | HTML, CSS, JavaScript |
| AI Integration | Google Gemini API |
| Database | Supabase |
| Image Processing | Pillow |
| Deployment | Render |
| Version Control | Git, GitHub |

## Project Structure

```text
MediTrack/
│
├── app.py
├── requirements.txt
├── schema.sql
├── .env.example
├── .gitignore
│
├── meditrack/
│   ├── __init__.py
│   ├── ai_extraction.py
│   ├── routes.py
│   ├── dates.py
│   └── supabase.py
│
├── templates/
│   ├── base.html
│   ├── dashboard.html
│   └── ...
│
├── static/
│   ├── css/
│   ├── js/
│   └── ...
│
└── tests/
```

## How It Works

1. The user uploads an image of a medicine package.
2. The application sends the image to Google Gemini AI for information extraction.
3. Gemini identifies the available medicine details, including its name, manufacturing date, expiry date, and batch number.
4. The extracted information is displayed for user verification.
5. The user can correct any inaccurate or missing information.
6. Once confirmed, the medicine details are saved to Supabase.
7. Users can manage their saved medicines and monitor their expiry information through the dashboard.

## Installation and Setup

### 1. Clone the Repository

```bash
git clone https://github.com/Vishnuvardhan-Ande/MediTrack.git
cd MediTrack
```

### 2. Create a Virtual Environment

```bash
python -m venv venv
```

Activate the environment:

**Windows:**
```bash
venv\Scripts\activate
```

**Linux / macOS:**
```bash
source venv/bin/activate
```

### 3. Install Dependencies

```bash
pip install -r requirements.txt
```

### 4. Configure Environment Variables

Create a `.env` file in the project root directory.

Add your API and database credentials using the exact variable names expected by the application:

```env
GEMINI_API_KEY=your_gemini_api_key
GEMINI_MODEL=gemini-3.5-flash-lite

SUPABASE_URL=your_supabase_project_url
SUPABASE_KEY=your_supabase_api_key

SECRET_KEY=your_secret_key
```

**Note:** Check `meditrack/supabase.py` and the Flask configuration for the exact Supabase and secret-key variable names used in your version. Do not commit your `.env` file or expose API credentials publicly.

### 5. Configure Supabase

1. Create a project in [Supabase](https://supabase.com/).
2. Open the SQL Editor in your Supabase dashboard.
3. Execute the SQL statements from `schema.sql`.
4. Configure the required database and storage resources.
5. Add the corresponding Supabase credentials to your `.env` file.

### 6. Run the Application

```bash
python app.py
```

Open your browser:

```text
http://localhost:5000
```

## Environment Variables

| Variable | Description |
|---|---|
| `GEMINI_API_KEY` | Google Gemini API key |
| `GEMINI_MODEL` | Gemini model used for extraction |
| Supabase credentials | Connect the application to Supabase |
| `SECRET_KEY` | Flask application secret, if configured |

Never hardcode sensitive credentials in the source code.

## Future Enhancements

- Automated medicine expiry notifications and reminders.
- Low-stock alerts and medicine inventory management.
- Improved extraction accuracy for different medicine packaging formats.
- Medicine usage history and analytics.
- Enhanced dashboard with expiry statistics.

## Disclaimer

MediTrack is a medicine information management tool. AI-extracted information may contain errors. Users should always verify medicine details, especially expiry dates and batch information, against the original packaging before relying on them.
