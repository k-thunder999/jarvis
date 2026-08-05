import os
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

# Google Gemini API key used for chat replies. Get one free at https://aistudio.google.com/apikey
# (no credit card required). Set this in your .env file.
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")

# Model used by the legacy /api/chat endpoint. gemini-2.5-flash is free on Gemini's
# free tier (text in/out) and also gets free Google Search grounding (shared 500
# requests/day with Flash-Lite) if you ever want to add search there too.
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")

# --- Image generation (app/routes/images.py) ---
# Primary: Cloudflare Workers AI — free tier gives 10,000 "neurons"/day (roughly
# 20-50 SDXL-Lightning images), no credit card. Needs a Cloudflare account:
#   1. Sign up free at https://dash.cloudflare.com
#   2. Grab your Account ID from the dashboard sidebar -> CLOUDFLARE_ACCOUNT_ID
#   3. Create an API token with "Workers AI: Read/Edit" permission -> CLOUDFLARE_API_TOKEN
#      (My Profile -> API Tokens -> Create Token)
CLOUDFLARE_ACCOUNT_ID = os.getenv("CLOUDFLARE_ACCOUNT_ID", "")
CLOUDFLARE_API_TOKEN = os.getenv("CLOUDFLARE_API_TOKEN", "")

# Fallback: Pollinations.ai — no account, no API key, no rate-limit budget to run
# out of (just a shared ~1 request/15s anonymous throttle). Used automatically if
# Cloudflare isn't configured, or its free daily neuron budget runs out mid-batch.

# Where generated/uploaded images are stored on disk.
STORAGE_DIR = BASE_DIR / "storage"
STORAGE_DIR.mkdir(exist_ok=True)

# SQLite database file for image metadata.
DATABASE_URL = f"sqlite:///{BASE_DIR / 'images.db'}"

# Comma-separated list of origins allowed to call this API from a browser.
ALLOWED_ORIGINS = os.getenv("ALLOWED_ORIGINS", "*").split(",")

# Max upload size for /upload endpoint, in bytes (default 10MB).
MAX_UPLOAD_SIZE = int(os.getenv("MAX_UPLOAD_SIZE", 10 * 1024 * 1024))
