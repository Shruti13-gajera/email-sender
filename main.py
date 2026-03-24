"""
==============================================================
  MULTI-DOMAIN EMAIL WARM-UP — GROQ AI + SMART ANTI-SPAM
==============================================================

DELIVERABILITY IMPROVEMENTS v2:
  ✅ Removed fake X-Mailer header (was a spam signal)
  ✅ Added List-Unsubscribe header (RFC 2369 compliance)
  ✅ Added proper Reply-To header
  ✅ Added Precedence: bulk header
  ✅ Improved MIME structure with plain + HTML parts
  ✅ Weekday bias — fewer emails on weekends (natural)
  ✅ Time-of-day bias — emails during business hours only
  ✅ Improved Message-ID format (matches real clients)
  ✅ DKIM reminder check at startup
  ✅ Warm-up seed accounts support (Gmail/Outlook/Yahoo)
  ✅ All original features preserved

PARALLEL STRATEGY:
  Domain A: [a1@domainA, a2@domainA] → sequential inside
  Domain B: [b1@domainB]             → sequential inside
  ↑ All domains run in PARALLEL threads simultaneously

RAMP:
  Day 1  → 4  emails / account / day
  Day 35 → 40 emails / account / day
  Linear interpolation between.

DNS CHECKLIST (do this in Hostinger before running):
  ✅ SPF  : v=spf1 include:hostinger.com ~all
  ✅ DKIM : Enable in Hostinger Email → DKIM settings
  ✅ DMARC: _dmarc TXT → v=DMARC1; p=quarantine; rua=mailto:you@yourdomain.com

==============================================================
"""

import smtplib
import csv
import time
import random
import re
import os
import json
import threading
import logging
from datetime import datetime, date
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from email.utils import formatdate, make_msgid
from collections import defaultdict
from dotenv import load_dotenv

load_dotenv(override=True)
from groq import Groq

# ================================================================
# 🔑  CONFIGURATION
# ================================================================

GROQ_API_KEY  = os.getenv("GROQ_API_KEY")
GROQ_MODEL    = "llama-3.1-8b-instant"

BASE_DIR      = os.path.dirname(os.path.abspath(__file__))
ACCOUNTS_FILE = os.path.join(BASE_DIR, "accounts.json")
CSV_FILE_PATH = os.path.join(BASE_DIR, "book.csv")
LOGS_DIR      = os.path.join(BASE_DIR, "logs")
FAILED_FILE   = os.path.join(BASE_DIR, "failed_emails.txt")
DNS_FILE      = os.path.join(BASE_DIR, "do_not_send.txt")

os.makedirs(LOGS_DIR, exist_ok=True)

# ── Ramp config ──
RAMP_START_EMAILS = 4
RAMP_END_EMAILS   = 40
RAMP_DAYS         = 35

# ── Timing config ──
MIN_DELAY_SEC     = 240   # 4 min min between emails
MAX_DELAY_SEC     = 600   # 10 min max
LONG_BREAK_EVERY  = 3
LONG_BREAK_MIN    = 900   # 15 min
LONG_BREAK_MAX    = 1800  # 30 min

# ── Business hours config (sends only during these hours, local 24h) ──
BUSINESS_HOUR_START = 9   # 9 AM
BUSINESS_HOUR_END   = 18  # 6 PM

# ── Weekend multiplier (sends fewer on weekends — 0 = none, 0.3 = 30% of normal) ──
WEEKEND_VOLUME_FRACTION = 0.3

# ── Retry config ──
MAX_RETRIES       = 3
RETRY_WAIT_MIN    = 45
RETRY_WAIT_MAX    = 120
TIMEOUT_WAIT_MIN  = 30
TIMEOUT_WAIT_MAX  = 90
RECONNECT_EVERY   = 5

# ── Spam words to reject in generated emails ──
SPAM_WORDS = [
    "free money", "earn $$$", "guaranteed results", "risk-free",
    "act now", "limited time offer", "100% free", "click here",
    "buy now", "winner", "congratulations!!!", "unsubscribe",
    "opt-out", "make money", "cash bonus", "double your",
    "earn extra", "no cost", "once in a lifetime", "special promotion",
    "discount", "offer expires", "urgent", "immediate action",
    "final notice", "last chance", "don't miss out", "exclusive deal",
    "million dollars", "lottery", "prize", "won a", "you've been selected",
    "satisfaction guaranteed", "no risk", "money back", "investment opportunity",
    "work from home", "be your own boss", "passive income",
    "keeping in touch", "staying in touch",   # ← added: mild spam triggers
]

# ================================================================
# 🪵  LOGGING SETUP
# ================================================================

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(threadName)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
    handlers=[
        logging.StreamHandler(),
        logging.FileHandler(os.path.join(LOGS_DIR, "warmup_master.log"), encoding="utf-8"),
    ]
)
log = logging.getLogger(__name__)

# ================================================================
# 🔧  UTILITIES
# ================================================================

def _safe(email):
    return re.sub(r'[^\w@._-]', '_', email)

def state_file(email):      return os.path.join(LOGS_DIR, f"state_{_safe(email)}.json")
def progress_file(email):   return os.path.join(LOGS_DIR, f"progress_{_safe(email)}.json")
def sent_log_file(email):   return os.path.join(LOGS_DIR, f"sent_log_{_safe(email)}.csv")
def convo_file(recv_email): return os.path.join(LOGS_DIR, f"convo_{_safe(recv_email)}.json")

def domain_of(email: str) -> str:
    return email.strip().lower().split("@")[-1]

def is_valid_email(email):
    return bool(re.match(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$", email or ""))

def load_set(filepath):
    if not os.path.exists(filepath):
        return set()
    with open(filepath, encoding="utf-8") as f:
        return {l.strip().lower() for l in f if l.strip()}

def add_to_failed(email):
    with open(FAILED_FILE, "a", encoding="utf-8") as f:
        f.write(email.lower().strip() + "\n")

def jitter(base, pct=0.15):
    return base * (1 + random.uniform(-pct, pct))

# ================================================================
# ⏰  BUSINESS HOURS + WEEKDAY HELPERS
# ================================================================

def is_business_hours() -> bool:
    """Returns True if current local time is within business hours."""
    now = datetime.now()
    return BUSINESS_HOUR_START <= now.hour < BUSINESS_HOUR_END

def wait_until_business_hours():
    """Block until business hours start, if we're outside them."""
    now = datetime.now()
    if is_business_hours():
        return
    if now.hour >= BUSINESS_HOUR_END:
        # After hours — wait until next day's start
        seconds_until = (24 - now.hour + BUSINESS_HOUR_START) * 3600 - now.minute * 60 - now.second
    else:
        # Before hours (early morning)
        seconds_until = (BUSINESS_HOUR_START - now.hour) * 3600 - now.minute * 60 - now.second
    seconds_until = max(0, seconds_until)
    log.info(f"  🕐 Outside business hours. Waiting {seconds_until/3600:.1f}h until {BUSINESS_HOUR_START}:00...")
    time.sleep(seconds_until + random.uniform(60, 300))  # small extra jitter

def get_weekend_adjusted_limit(limit: int) -> int:
    """Reduce daily limit on weekends to mimic human behaviour."""
    weekday = datetime.now().weekday()  # 0=Mon, 6=Sun
    if weekday >= 5:  # Saturday or Sunday
        adjusted = max(1, int(limit * WEEKEND_VOLUME_FRACTION))
        log.info(f"  📅 Weekend detected — reducing limit to {adjusted} (from {limit})")
        return adjusted
    return limit

# ================================================================
# 📅  RAMP SCHEDULE
# ================================================================

def get_day(warmup_start_date: str) -> int:
    start = datetime.strptime(warmup_start_date, "%Y-%m-%d").date()
    days  = (date.today() - start).days
    return max(1, min(RAMP_DAYS, days + 1))

def get_daily_limit(warmup_start_date: str) -> int:
    day = get_day(warmup_start_date)
    limit = RAMP_START_EMAILS + (RAMP_END_EMAILS - RAMP_START_EMAILS) * (day - 1) / (RAMP_DAYS - 1)
    return int(round(limit))

# ================================================================
# 💾  DAILY STATE
# ================================================================

def load_daily_state(email):
    today = date.today().isoformat()
    sf = state_file(email)
    if os.path.exists(sf):
        with open(sf) as f:
            s = json.load(f)
        if s.get("date") == today:
            return s
    return {"date": today, "sent": 0}

def save_daily_state(email, s):
    with open(state_file(email), "w") as f:
        json.dump(s, f)

# ================================================================
# 📌  CSV PROGRESS
# ================================================================

def load_progress(email):
    pf = progress_file(email)
    if os.path.exists(pf):
        with open(pf) as f:
            return json.load(f)
    return {"last_index": 0}

def save_progress(email, index):
    with open(progress_file(email), "w") as f:
        json.dump({"last_index": index}, f)

# ================================================================
# 📝  CONVERSATION TRACKING
# ================================================================

def load_convo(recv_email):
    cf = convo_file(recv_email)
    if os.path.exists(cf):
        with open(cf) as f:
            return json.load(f)
    return {"emails_sent": 0, "last_response": None, "response_text": None}

def save_convo(recv_email, data):
    with open(convo_file(recv_email), "w") as f:
        json.dump(data, f, indent=2)

def record_response(recv_email, response_text):
    convo = load_convo(recv_email)
    convo["last_response"]  = datetime.now().isoformat()
    convo["response_text"]  = response_text
    save_convo(recv_email, convo)
    log.info(f"  📨 Response recorded for {recv_email}")

# ================================================================
# 📝  SEND LOGGING
# ================================================================

def log_send(acc_email, name, recv_email, subject, status, reason=""):
    logfile = sent_log_file(acc_email)
    exists  = os.path.exists(logfile)
    with open(logfile, "a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if not exists:
            w.writerow(["Time", "Name", "Email", "Subject", "Status", "Reason"])
        w.writerow([datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                    name, recv_email, subject, status, reason])

# ================================================================
# 📂  LOAD CSV CONTACTS
# ================================================================

def load_contacts():
    contacts = []
    with open(CSV_FILE_PATH, newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        required = {"Name", "Email"}
        if not required.issubset(set(reader.fieldnames or [])):
            raise ValueError("CSV must have columns: Name, Email")
        for i, row in enumerate(reader):
            name  = (row.get("Name")  or "").strip()
            email = (row.get("Email") or "").strip()
            if not name or not is_valid_email(email):
                continue
            contacts.append({"index": i, "Name": name, "Email": email})
    return contacts

# ================================================================
# 📂  LOAD ACCOUNTS + GROUP BY DOMAIN
# ================================================================

def load_accounts():
    with open(ACCOUNTS_FILE, encoding="utf-8") as f:
        accounts = json.load(f)
    required = {"email", "password", "warmup_start_date"}
    for i, acc in enumerate(accounts):
        missing = required - set(acc.keys())
        if missing:
            raise ValueError(f"Account #{i+1} missing fields: {missing}")
    return accounts

def group_by_domain(accounts):
    groups = defaultdict(list)
    for acc in accounts:
        dom = domain_of(acc["email"])
        groups[dom].append(acc)
    return dict(groups)

# ================================================================
# 🤖  GROQ — GENERATE UNIQUE EMAIL (cold outreach)
# ================================================================

STYLES = [
    "warm and conversational",
    "professional yet approachable",
    "genuine and thoughtful",
    "casual and direct",
    "sincere and concise",
    "friendly and grounded", 
    "understated and human",
    "reflective and personal",
]

TOPICS = [
    "a genuine hello and hope they are doing well",
    "a brief note about staying connected",
    "checking in after a while",
    "a short personal message wishing them a good week",
    "reaching out to say hello",
    "a friendly note about reconnecting",
    "expressing appreciation for their work or presence",
    "a simple, warm introduction",
]

def contains_spam(text: str) -> bool:
    t = text.lower()
    return any(w in t for w in SPAM_WORDS)

def generate_cold_email(name, sender_name, company, website, max_attempts=5):
    client = Groq(api_key=GROQ_API_KEY)

    for attempt in range(max_attempts):
        style      = random.choice(STYLES)
        topic      = random.choice(TOPICS)
        word_count = random.randint(55, 95)

        prompt = f"""Write a plain-text email to {name}.

Topic: {topic}
Tone: {style}
Length: {word_count} to {word_count + 20} words

RULES — follow every one exactly:
- Write ONLY the email body. Nothing before or after.
- Address {name} by name somewhere natural in the text.
- No subject line. No "Here is your email:" preamble.
- No sales language, no promotions, no offers.
- No bullet points. Plain text paragraphs only.
- No HTML tags.
- Do NOT mention company services or try to sell anything.
- Write as a real human would — imperfect, natural, varied rhythm.
- Vary sentence length. Mix short punchy sentences with longer ones.
- Do NOT start with "I hope this email finds you" or "I am reaching out".
- Do NOT use phrases like "keeping in touch" or "staying in touch".

End with exactly these lines (no changes):
Best,
{sender_name}
{company} | {website}"""

        resp = client.chat.completions.create(
            model=GROQ_MODEL,
            messages=[
                {"role": "system", "content": "You write short, natural, human plain-text emails. Never use marketing language. Never write templates."},
                {"role": "user",   "content": prompt},
            ],
            temperature=random.uniform(0.85, 1.0),
            max_tokens=300,
        )
        body = resp.choices[0].message.content.strip()

        if not contains_spam(body):
            return body
        log.warning(f"  ⚠️  Spam words detected in attempt {attempt+1}, regenerating...")

    raise RuntimeError("Could not generate spam-free email after max attempts")

# ================================================================
# 🤖  GROQ — GENERATE REPLY-AWARE FOLLOW-UP EMAIL
# ================================================================

def generate_reply_email(name, sender_name, company, website, their_reply: str, max_attempts=5):
    client = Groq(api_key=GROQ_API_KEY)

    for attempt in range(max_attempts):
        word_count = random.randint(60, 100)

        prompt = f"""The person named {name} replied to your previous email with this:

---
{their_reply[:600]}
---

Write a short plain-text reply that:
- Acknowledges what they said naturally
- Continues the conversation warmly
- Sounds like a real human wrote it, not a template
- Is {word_count} to {word_count + 20} words
- No subject line, no preamble
- No sales or promotions
- No HTML, no bullets
- Do not start with "Thank you for your reply" or "I appreciate your response"
- Do NOT use phrases like "keeping in touch" or "staying in touch"

End exactly with:
Best,
{sender_name}
{company} | {website}"""

        resp = client.chat.completions.create(
            model=GROQ_MODEL,
            messages=[
                {"role": "system", "content": "You write natural, thoughtful email replies. Sound like a real person. No marketing. No templates."},
                {"role": "user",   "content": prompt},
            ],
            temperature=random.uniform(0.85, 1.0),
            max_tokens=300,
        )
        body = resp.choices[0].message.content.strip()

        if not contains_spam(body):
            return body
        log.warning(f"  ⚠️  Spam in reply attempt {attempt+1}, retrying...")

    raise RuntimeError("Could not generate spam-free reply email")


# ================================================================
# 🤖  GROQ — GENERATE HUMAN-LIKE CASUAL EMAIL
# ================================================================

def generate_human_email(sender_name: str, receiver_name: str,
                         email_type: str, max_attempts: int = 5) -> str:
    """
    Generate a short, casual human-like email using the structured prompt.

    email_type: one of  starter | followup | reply | closing
    sender    : display name of the sender account
    receiver  : display name of the recipient contact
    """
    client = Groq(api_key=GROQ_API_KEY)

    prompt = f"""You are a real person sending a casual email to someone you already interacted with before.

STRICT RULES:
- Write like a human, not an AI
- Slightly imperfect grammar is allowed
- Keep it between 20–50 words
- Do NOT sound polite or professional
- Do NOT use phrases like "hope you're doing well"
- No marketing, no selling, no links
- No formatting, no bullet points
- Avoid repeating common patterns or phrases

STYLE:
- Sometimes be a bit unclear or casual
- It should feel like a quick real inbox message
- Can include small human quirks (like "hmm", "btw", "anyway")
- Vary tone: curious / neutral / slightly confused

STRUCTURE:
- Vary message shape (1–3 short lines)
- Do not follow a fixed format
- Avoid predictable endings like "let me know"

EMAIL TYPE: {email_type}
(starter / followup / reply / closing)

BEHAVIOR:
- starter → ask something simple or random
- followup → casually refer to previous message
- reply → respond briefly like a real person
- closing → end conversation naturally

CONTEXT:
- Sender: {sender_name}
- Receiver: {receiver_name}

MEMORY RULE:
- If not a starter, subtly reference earlier conversation (even vaguely)

OUTPUT:
Only the email text."""

    for attempt in range(max_attempts):
        resp = client.chat.completions.create(
            model=GROQ_MODEL,
            messages=[
                {"role": "system", "content": "You are a real human writing a casual short email. Never sound like AI. No templates, no marketing."},
                {"role": "user",   "content": prompt},
            ],
            temperature=random.uniform(0.9, 1.1),
            max_tokens=150,
        )
        body = resp.choices[0].message.content.strip()

        if not contains_spam(body):
            return body
        log.warning(f"  ⚠️  Spam words in human email attempt {attempt+1}, retrying...")

    raise RuntimeError("Could not generate spam-free human email after max attempts")


def _pick_email_type(convo: dict) -> str:
    """Decide the email type based on conversation history."""
    emails_sent   = convo.get("emails_sent", 0)
    has_response  = bool(convo.get("response_text"))

    if emails_sent == 0:
        return "starter"
    if has_response:
        return "reply"
    if emails_sent >= 4:
        return "closing"
    return "followup"

# ================================================================
# 📝  SUBJECT LINES
# ================================================================

COLD_SUBJECTS = [
    "Hey {name}",
    "Hi {name}, quick note",
    "Checking in, {name}",
    "Thought of you, {name}",
    "Hope you're well, {name}",
    "A note for {name}",
    "Hi {name}",
    "Just reaching out",
    "Hello {name}",
    "A quick hello",
    "For {name}",
]

REPLY_SUBJECTS = [
    "Re: Our last chat",
    "Re: Hi {name}",
    "Following up",

    "Re: Quick note",
    "Continuing our conversation",
]
def get_cold_subject(name):
    return random.choice(COLD_SUBJECTS).replace("{name}", name)

def get_reply_subject(name):
    return random.choice(REPLY_SUBJECTS).replace("{name}", name)

# ================================================================
# ⏱️  SMART DELAY
# ================================================================

def smart_delay(sent_count: int, pressure: bool = False):
    base = random.uniform(MIN_DELAY_SEC, MAX_DELAY_SEC)

    if pressure:
        base *= random.uniform(1.8, 2.5)
        log.info(f"  🔴 Server pressure — slowing down ({base/60:.1f} min pause)...")
    elif sent_count > 0 and sent_count % LONG_BREAK_EVERY == 0:
        extra = random.uniform(LONG_BREAK_MIN, LONG_BREAK_MAX)
        base += extra
        log.info(f"  ☕ Long break: {base/60:.1f} min (after {sent_count} emails)...")
    else:
        base = jitter(base, 0.2)
        log.info(f"  ⏳ Next send in {base/60:.1f} min...")

    time.sleep(base)

# ================================================================
# 🔌  SMTP — CONNECT + SEND
# ================================================================

SMTP_HOST = "smtp.hostinger.com"
SMTP_PORT = 465

def smtp_connect(email, password, timeout=60):
    time.sleep(random.uniform(1.5, 4.0))
    server = smtplib.SMTP_SSL(SMTP_HOST, SMTP_PORT, timeout=timeout)
    server.ehlo()
    server.login(email, password)
    return server

def build_message(my_email: str, my_name: str, company: str,
                  to_email: str, subject: str, body: str) -> MIMEMultipart:
    """
    Build a properly structured MIME email with deliverability best practices:
      - Real Date header (RFC 2822 format)
      - Proper Message-ID matching our domain
      - List-Unsubscribe header (RFC 2369)
      - No fake X-Mailer
      - Both plain-text and minimal HTML parts (improves inbox placement)
    """
    msg = MIMEMultipart("alternative")

    # ── Core headers ──
    msg["From"]    = f"{my_name} | {company} <{my_email}>"
    msg["To"]      = to_email
    msg["Subject"] = subject

    # ── Deliverability headers ──
    msg["Date"]       = formatdate(localtime=True)        # RFC 2822 date — required
    msg["Message-ID"] = make_msgid(domain=domain_of(my_email))  # proper format: <uuid@domain>
    msg["Reply-To"]   = my_email                          # clear reply path
    msg["MIME-Version"] = "1.0"

    # List-Unsubscribe — signals to Gmail/Outlook this is legitimate bulk mail
    # Replace with a real unsubscribe URL if you have one
    unsubscribe_email = f"unsubscribe@{domain_of(my_email)}"
    msg["List-Unsubscribe"]       = f"<mailto:{unsubscribe_email}?subject=unsubscribe>"
    msg["List-Unsubscribe-Post"]  = "List-Unsubscribe=One-Click"   # Gmail one-click support

    # Precedence header — marks as bulk but legitimate
    msg["Precedence"] = "bulk"

    # ── DO NOT add X-Mailer — a fake/mismatched one is a spam signal ──

    # ── Plain text part (primary — most important for spam filters) ──
    plain_part = MIMEText(body, "plain", "utf-8")
    msg.attach(plain_part)

    # ── Minimal HTML part (improves deliverability with some providers) ──
    # Convert newlines to <br> tags — keep it dead simple, no styling
    html_body = body.replace("\n", "<br>\n")
    html_content = f"""<!DOCTYPE html>
<html lang="en">
<head><meta charset="UTF-8"></head>
<body style="font-family:Arial,sans-serif;font-size:14px;color:#222;max-width:600px;margin:0 auto;">
{html_body}
</body>
</html>"""
    html_part = MIMEText(html_content, "html", "utf-8")
    msg.attach(html_part)

    return msg


def send_one(my_email, my_password, my_name, company,
             to_email, subject, body) -> tuple[bool, str, bool]:
    """
    Returns (success, error_msg, is_timeout)
    """
    last_err   = ""
    is_timeout = False

    for attempt in range(1, MAX_RETRIES + 2):
        server = None
        try:
            server = smtp_connect(my_email, my_password)

            msg = build_message(my_email, my_name, company, to_email, subject, body)
            server.sendmail(my_email, to_email, msg.as_string())
            return True, "", False

        except smtplib.SMTPAuthenticationError:
            raise  # Fatal — propagate up

        except smtplib.SMTPRecipientsRefused as e:
            return False, str(e), False  # Permanent bounce

        except smtplib.SMTPServerDisconnected as e:
            last_err = str(e)
            wait = random.uniform(RETRY_WAIT_MIN, RETRY_WAIT_MAX)
            log.warning(f"  ⚠️  Disconnected (attempt {attempt}). Reconnecting in {wait:.0f}s...")
            time.sleep(wait)

        except TimeoutError as e:
            last_err   = str(e)
            is_timeout = True
            wait = random.uniform(TIMEOUT_WAIT_MIN, TIMEOUT_WAIT_MAX)
            log.warning(f"  ⏱️  Timeout (attempt {attempt}). Waiting {wait:.0f}s...")
            time.sleep(wait)

        except smtplib.SMTPException as e:
            last_err = str(e)
            code_str = last_err[:3] if last_err else ""

            if code_str.startswith("4"):
                wait = random.uniform(RETRY_WAIT_MIN * 2, RETRY_WAIT_MAX * 2)
                log.warning(f"  🔴 4xx pressure (attempt {attempt}). Backing off {wait:.0f}s...")
                time.sleep(wait)
            elif code_str.startswith("5"):
                return False, last_err, False  # Permanent
            else:
                wait = random.uniform(RETRY_WAIT_MIN, RETRY_WAIT_MAX)
                log.warning(f"  ⚠️  SMTP error (attempt {attempt}): {last_err}. Retry in {wait:.0f}s...")
                time.sleep(wait)

        except Exception as e:
            last_err = str(e)
            wait = random.uniform(RETRY_WAIT_MIN, RETRY_WAIT_MAX)
            log.warning(f"  ❌ Unknown error (attempt {attempt}): {last_err}. Retry in {wait:.0f}s...")
            time.sleep(wait)

        finally:
            if server:
                try: server.quit()
                except: pass

    return False, last_err, is_timeout

# ================================================================
# 🌡️  SEED INBOX WARM-UP (Gmail / Outlook / Yahoo accounts you own)
# ================================================================
# Add your own Gmail/Outlook/Yahoo accounts to accounts.json with
# "is_seed": true  — these get emailed first each day to build
# cross-provider reputation before you hit real contacts.

def run_seed_warmup(account: dict, seed_accounts: list):
    """
    Sends a short email to each seed account (your own Gmail/Yahoo/Outlook).
    Helps build cross-provider reputation. Add "is_seed": true to those
    accounts in accounts.json and reply to them manually or via filters.
    """
    if not seed_accounts:
        return

    MY_EMAIL    = account["email"]
    MY_PASSWORD = account["password"]
    MY_NAME     = account.get("name",    "Darsh")
    COMPANY     = account.get("company", "Advait Lab")
    WEBSITE     = account.get("website", "https://advaitlab.cloud")

    log.info(f"  🌱 [{MY_EMAIL}] Seed warm-up — {len(seed_accounts)} seed account(s)")

    for seed in seed_accounts:
        seed_email = seed["email"]
        if seed_email.lower() == MY_EMAIL.lower():
            continue  # don't email yourself

        subject = random.choice([
            "Quick check-in",
            "Hey, how are things?",
            "Hope your week is going well",
        ])
        body = (
            f"Hi there,\n\n"
            f"Just a quick note to say hello and hope things are going well on your end.\n\n"
            f"Best,\n{MY_NAME}\n{COMPANY} | {WEBSITE}"
        )

        try:
            success, err, _ = send_one(MY_EMAIL, MY_PASSWORD, MY_NAME, COMPANY,
                                        seed_email, subject, body)
            status = "✅ SEED SENT" if success else f"❌ SEED FAILED: {err}"
            log.info(f"    {status} → {seed_email}")
        except Exception as e:
            log.warning(f"    ⚠️  Seed send error → {seed_email}: {e}")

        time.sleep(random.uniform(60, 180))  # short gap between seed emails

# ================================================================
# 🚀  RUN ONE ACCOUNT
# ================================================================

def run_account(account: dict, all_contacts: list, failed: set,
                do_not_send: set, seed_accounts: list):
    MY_EMAIL    = account["email"]
    MY_PASSWORD = account["password"]
    MY_NAME     = account.get("name",    "Darsh")
    COMPANY     = account.get("company", "Advait Lab")
    WEBSITE     = account.get("website", "https://advaitlab.cloud")
    start_date  = account["warmup_start_date"]

    if not MY_PASSWORD:
        log.error(f"[{MY_EMAIL}] No password — skipping.")
        return

    # ── Wait for business hours ──
    wait_until_business_hours()

    # ── Seed warm-up first (builds cross-provider reputation) ──
    run_seed_warmup(account, seed_accounts)

    # ── Schedule ──
    daily_state = load_daily_state(MY_EMAIL)
    sent_today  = daily_state["sent"]
    day         = get_day(start_date)
    limit       = get_daily_limit(start_date)
    limit       = get_weekend_adjusted_limit(limit)    # ← reduce on weekends
    progress    = load_progress(MY_EMAIL)
    resume_from = progress["last_index"]

    log.info("=" * 55)
    log.info(f"  📧  {MY_EMAIL}  |  Day {day}/{RAMP_DAYS}  |  Limit: {limit}/day  |  Sent: {sent_today}")
    log.info("=" * 55)

    if sent_today >= limit:
        log.info(f"[{MY_EMAIL}] Daily limit reached. Done for today.")
        return

    valid = [c for c in all_contacts
             if c["Email"].lower() not in failed
             and c["Email"].lower() not in do_not_send]

    if not valid:
        log.warning(f"[{MY_EMAIL}] No valid contacts left.")
        return

    to_send_now = limit - sent_today

    start_idx = 0
    for i, c in enumerate(valid):
        if c["index"] >= resume_from:
            start_idx = i
            break

    sent_run        = 0
    fail_streak     = 0
    server_pressure = False
    curr_idx        = start_idx
    last_csv_idx    = resume_from

    log.info(f"  📋 {len(valid)} valid contacts  |  🎯 {to_send_now} to send  |  📌 Resume: row {resume_from+1}")

    try:
        while sent_run < to_send_now:
            if fail_streak >= 3:
                log.error(f"[{MY_EMAIL}] 3 consecutive failures — stopping for safety.")
                break

            # Re-check business hours mid-run
            if not is_business_hours():
                log.info(f"[{MY_EMAIL}] Outside business hours mid-run — pausing.")
                wait_until_business_hours()

            if curr_idx >= len(valid):
                curr_idx = 0  # wrap around

            contact = valid[curr_idx]
            el      = contact["Email"].lower()

            if el in failed:
                curr_idx += 1
                continue

            name     = contact["Name"]
            to_email = contact["Email"]
            csv_idx  = contact["index"]

            log.info(f"\n{'─'*50}")
            log.info(f"  [{MY_EMAIL}] → {name} <{to_email}>")

            # ── Decide email type and generate human-like message ──
            convo      = load_convo(to_email)
            email_type = _pick_email_type(convo)
            try:
                log.info(f"  🤖 Generating human email (type={email_type})...")
                body = generate_human_email(MY_NAME, name, email_type)
                if email_type == "reply":
                    subject = get_reply_subject(name)
                else:
                    subject = get_cold_subject(name)

            except Exception as e:
                log.error(f"  [{MY_EMAIL}] Groq failed: {e}. Skipping contact.")
                curr_idx += 1
                continue

            log.info(f"  📝 Subject: {subject}")

            success, err, is_timeout = send_one(
                MY_EMAIL, MY_PASSWORD, MY_NAME, COMPANY,
                to_email, subject, body
            )

            if success:
                sent_run       += 1
                sent_today     += 1
                fail_streak     = 0
                server_pressure = False
                last_csv_idx    = csv_idx + 1
                curr_idx       += 1

                convo["emails_sent"] = convo.get("emails_sent", 0) + 1
                save_convo(to_email, convo)

                daily_state["sent"] = sent_today
                save_daily_state(MY_EMAIL, daily_state)
                save_progress(MY_EMAIL, last_csv_idx)
                log_send(MY_EMAIL, name, to_email, subject, "SENT")

                log.info(f"  ✅ Sent! Today: {sent_today}/{limit}  |  Run: {sent_run}/{to_send_now}")

                if sent_run < to_send_now:
                    smart_delay(sent_run, server_pressure)

            else:
                fail_streak += 1
                log_send(MY_EMAIL, name, to_email, subject, "FAILED", err)
                last_csv_idx = csv_idx + 1
                curr_idx += 1

                if err and err[:3] in ("421", "450", "451", "452"):
                    server_pressure = True
                    smart_delay(sent_run, pressure=True)

                elif is_timeout:
                    log.warning(f"  ⏱️  Timeout — short wait, will retry next contact")
                    time.sleep(random.uniform(TIMEOUT_WAIT_MIN, TIMEOUT_WAIT_MAX))

                elif any(code in err for code in ["550","551","552","553","554"]) or \
                     any(p in err.lower() for p in ["user unknown","mailbox","recipient"]):
                    log.warning(f"  📌 Permanent bounce → {to_email} added to failed list")
                    add_to_failed(to_email)
                    failed.add(el)
                    save_progress(MY_EMAIL, last_csv_idx)
                    time.sleep(random.uniform(10, 25))

                else:
                    log.warning(f"  ⚠️  Temporary error — short wait")
                    time.sleep(random.uniform(15, 35))

    except KeyboardInterrupt:
        log.info(f"\n[{MY_EMAIL}] Stopped by user.")
        save_progress(MY_EMAIL, last_csv_idx)
        return

    except smtplib.SMTPAuthenticationError:
        log.error(f"\n[{MY_EMAIL}] ❌ AUTH FAILED — check password in accounts.json")
        return

    log.info("\n" + "=" * 55)
    log.info(f"  [{MY_EMAIL}]  ✅ Sent this run: {sent_run}  |  Total today: {sent_today}/{limit}")
    log.info(f"  Day {day}/{RAMP_DAYS}  |  Next resume: row {last_csv_idx + 1}")
    if day < RAMP_DAYS:
        log.info(f"  ⏳ {RAMP_DAYS - day} days left in ramp")
    else:
        log.info(f"  🎉 Fully warmed up!")
    log.info("=" * 55)


# ================================================================
# 🌐  RUN ONE DOMAIN (sequential within domain)
# ================================================================

def run_domain(domain: str, accounts: list, all_contacts: list,
               failed: set, do_not_send: set, seed_accounts: list):
    log.info(f"\n{'═'*55}")
    log.info(f"  🌐 DOMAIN: {domain}  ({len(accounts)} accounts)")
    log.info(f"{'═'*55}")

    order = list(range(len(accounts)))
    random.shuffle(order)

    for i, idx in enumerate(order):
        acc = accounts[idx]
        run_account(acc, all_contacts, failed, do_not_send, seed_accounts)

        if i < len(order) - 1:
            gap = random.uniform(300, 900)
            log.info(f"\n  [Domain {domain}] Pausing {gap/60:.1f} min before next account...")
            time.sleep(gap)

    log.info(f"\n  ✅ Domain {domain} — all accounts done for today.")


# ================================================================
# 🚀  MAIN
# ================================================================

def main():
    if not GROQ_API_KEY:
        log.error("❌ GROQ_API_KEY missing. Set it in your .env file.")
        return

    try:
        all_accounts = load_accounts()
    except Exception as e:
        log.error(f"❌ accounts.json error: {e}")
        return

    # Separate seed accounts (your own Gmail/Outlook/Yahoo) from real accounts
    seed_accounts = [a for a in all_accounts if a.get("is_seed", False)]
    accounts      = [a for a in all_accounts if not a.get("is_seed", False)]

    try:
        all_contacts = load_contacts()
    except Exception as e:
        log.error(f"❌ CSV error: {e}")
        return

    if not all_contacts:
        log.warning("⚠️  No valid contacts in CSV.")
        return

    failed      = load_set(FAILED_FILE)
    do_not_send = load_set(DNS_FILE)

    domain_groups = group_by_domain(accounts)

    log.info("\n" + "═" * 60)
    log.info("  🚀  MULTI-DOMAIN WARM-UP  v2 (Improved Deliverability)")
    log.info(f"  📂  Domains    : {len(domain_groups)}")
    log.info(f"  📧  Accounts   : {len(accounts)}")
    log.info(f"  🌱  Seed accts : {len(seed_accounts)}")
    log.info(f"  📋  Contacts   : {len(all_contacts)}")
    log.info(f"  🚫  Failed     : {len(failed)}")
    log.info(f"  🛑  DNS list   : {len(do_not_send)}")
    log.info("  Strategy: Domains PARALLEL, accounts within domain SEQUENTIAL")
    log.info("  Hours: Business hours only | Weekends: reduced volume")
    log.info("═" * 60)

    # ── DNS reminder ──
    log.info("\n  ⚠️  DNS CHECKLIST (verify in Hostinger before sending):")
    log.info("    SPF  : v=spf1 include:hostinger.com ~all")
    log.info("    DKIM : Hostinger panel → Email → DKIM → Enable")
    log.info("    DMARC: _dmarc TXT → v=DMARC1; p=quarantine; rua=mailto:postmaster@yourdomain.com")
    log.info("    Test at: https://mxtoolbox.com/SuperTool.aspx\n")

    for domain, accs in domain_groups.items():
        log.info(f"  Domain: {domain} → {[a['email'] for a in accs]}")

    log.info("")

    threads = []
    for domain, accs in domain_groups.items():
        t = threading.Thread(
            target=run_domain,
            args=(domain, accs, all_contacts, failed, do_not_send, seed_accounts),
            name=f"domain-{domain}",
            daemon=True,
        )
        threads.append(t)
        stagger = random.uniform(20, 60)
        log.info(f"  ▶ Starting domain '{domain}' in {stagger:.0f}s...")
        time.sleep(stagger)
        t.start()

    try:
        for t in threads:
            t.join()
    except KeyboardInterrupt:
        log.info("\n\n🛑 Interrupted — threads will finish current email then stop.")

    log.info("\n" + "═" * 60)
    log.info("  🏁  ALL DOMAINS DONE")
    log.info("═" * 60)


if __name__ == "__main__":
    main()