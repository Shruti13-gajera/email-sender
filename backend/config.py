import os
from dotenv import load_dotenv

# Project root = parent of the `backend` package (same folder as run.py).
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(BASE_DIR, "data")
# Load secrets from project root only — not from venv/Scripts/.env
_root_env = os.path.join(BASE_DIR, ".env")
load_dotenv(_root_env, override=True)
# Optional: also pick up a .env in the current working directory when you run tools from elsewhere
load_dotenv(override=True)

# Data File Paths
ACCOUNTS_FILE = os.path.join(DATA_DIR, "accounts.json")
STATE_FILE = os.path.join(DATA_DIR, "warmup_state.json")
MESSAGE_LOG_FILE = os.path.join(DATA_DIR, "message_log.json")
BOOK_CSV = os.path.join(DATA_DIR, "book.csv")
CONFIG_FILE = os.path.join(DATA_DIR, "config.json")
LOCK_FILE = os.path.join(BASE_DIR, "warmup.lock")

# Tracking Settings
TRACKING_BASE_URL = os.getenv("TRACKING_BASE_URL", "http://localhost:5000/api")

# SMTP Settings
SMTP_SERVER = "smtp.hostinger.com"
SMTP_PORT = 587

# Engine Constants (from master script)
WARMUP_DAYS = 35
START_DAILY_LIMIT = 4
END_DAILY_LIMIT = 40
MIN_CYCLE_SLEEP = 60
MAX_CYCLE_SLEEP = 120
MIN_SEND_DELAY = 90
MAX_SEND_DELAY = 600
LONG_BREAK_AFTER_EVERY = 4
MIN_LONG_BREAK = 1800
MAX_LONG_BREAK = 2000
SEND_START_HOUR = 8
SEND_END_HOUR = 20

# AI Settings
GROQ_API_KEY = os.getenv("GROQ_API_KEY")
AI_MODEL = "llama-3.1-8b-instant"

# Spam words
SPAM_WORDS = [
    "free", "offer", "buy", "discount", "click here", "sale",
    "limited time", "act now", "guarantee", "winner", "urgent",
    "amazing", "secret", "profit", "credit", "cheap", "risk-free",
    "apply now", "order now", "special promotion", "winner", "congratulations"
]

# Extended subjects from master script
SUBJECTS = [
    "Saturday brunch?",
    "About the park plan",
    "Checking Saturday timing",
    "That brunch place downtown",
    "Quick thought on Sunday",
    "Weather looks nice Saturday",
    "just a thought",
    "wanted to ask",
    "quick check-in",
    "circling back",
    "touching base",
    "a quick follow-up",
    "checking in",
    "little update",
    "one quick thing",
    "something small",
    "meant to ask",
    "wanted your thoughts",
    "thought I’d reach out",
    "quick follow-up here",
    "just reaching out",
    "small follow-up",
    "back on this",
    "one quick note",
    "wanted to follow up",
    "checking back in",
    "a small question",
    "just a quick one",
    "quick thought",
    "thought I’d check in",
    "following up here",
    "wanted to circle back",
    "quick touch base",
    "just a note",
    "one small thing",
    "a quick update"
]

EMAIL_PROMPT = """
You are a real person sending a natural, professional yet slightly casual email to someone you already have a working or personal relationship with.

STRICT RULES:
- Length: 75 to 125 words (must be substantial but concise)
- Human tone: Sound like a busy but friendly person, not a bot.
- Reliable Content: Add 1-2 specific, realistic details to make the email feel like a real check-in or follow-up (e.g., mentioning a quick thought on a recent topic, a project update, or a scheduling question).
- Avoid Clichés: Do NOT use "hope you're doing well" or "hope this finds you healthy."
- No Spam: No sales, no marketing, no promotion, no links, no attachments.
- No Spammy Words: Stay far away from words like "guaranteed," "profit," "limited time," or "act now."
- Plain Text Style: No formal sign-offs like "Best Regards" unless it feels completely natural.
- Can ask one simple question related to the context.

TYPE: {email_type}
SENDER NAME: {sender_name}
RECEIVER NAME: {receiver_name}

PREVIOUS CONTEXT (if any):
{previous_email}

OUTPUT:
Return the response in this exact format:
Subject: [A short, relevant, specific subject line 3-6 words]
[Email body text starts here]
"""
