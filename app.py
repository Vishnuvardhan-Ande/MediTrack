"""MediTrack development entry point."""

import os
from dotenv import load_dotenv

load_dotenv()

from meditrack import create_app

app = create_app()
print("Gemini model:", app.config["GEMINI_MODEL"])
print("Gemini API key loaded:", bool(app.config["GEMINI_API_KEY"]))
if __name__ == "__main__":
    app.run(
        host="0.0.0.0",
        port=int(os.environ.get("PORT", "5000")),
        debug=False
    )