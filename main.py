"""
==============================================================
  HOSTINGER EMAIL SENDER — GROQ AI + CSV + ANTI-SPAM
==============================================================

WHAT THIS DOES:
  - Reads recipients from your CSV (Name + Email columns)
  - Uses Groq AI to generate a UNIQUE email for every person
  - Sends from your ONE Hostinger account
  - Built-in warm-up ramp: slow start, increases each week
  - Anti-spam: random delays, human-like timing, plain text only
  - Auto-logs every send to sent_log.csv

SETUP CHECKLIST (do once):
---------------------------
1. Hostinger DNS — add these records in Hostinger panel:
   → Domains → advaitlab.cloud → DNS Zone Manager

   SPF  : Type=TXT  Host=@
          Value= v=spf1 include:hostinger.com ~all

   DMARC: Type=TXT  Host=_dmarc
          Value= v=DMARC1; p=none; rua=mailto:reachtodarsh@advaitlab.cloud

   DKIM : Hostinger → Email → Email Accounts → your account → DKIM
          Copy the record they show → add to DNS

2. Get your Groq API key free at: https://console.groq.com
   Paste it in GROQ_API_KEY below

3. Set your CSV path in CSV_FILE_PATH below
   CSV must have columns: Name, Email

4. Run once per day — script stops at daily limit automatically
==============================================================
"""

import smtplib
import csv
import time
import random
import re
import os
import json
from datetime import datetime, date
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from dotenv import load_dotenv
load_dotenv(override=True)
from groq import Groq


GROQ_API_KEY = os.getenv("GROQ_API_KEY")
print("*"*100,GROQ_API_KEY)
MY_EMAIL = os.getenv("MY_EMAIL")
MY_PASSWORD = os.getenv("MY_PASSWORD")

# ================================================================
# 🔑  FILL THESE — ONLY SECTION YOU NEED TO EDIT
# ================================================================

MY_NAME     = "Darsh"
COMPANY     = "Advait Lab"
WEBSITE     = "https://advaitlab.cloud"
            # ← Get free at console.groq.com
GROQ_MODEL   = "llama-3.1-8b-instant"

# Your CSV file — must have columns: Name, Email
CSV_FILE_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "book.csv")

# When you FIRST run this script, set this to today's date
# Format: YYYY-MM-DD  e.g. "2025-06-10"
WARMUP_START_DATE = "2026-03-18"   # ← Change to today's date

# ================================================================
# ⚙️  WARM-UP SCHEDULE — auto increases each day
#     Day 1: 4/day  →  Day 28: 100/day
# ================================================================

# ================================================================
# 🛡️  ANTI-SPAM TIMING — do not reduce these
# ================================================================
MIN_DELAY_SEC = 300    # 4 min minimum between emails
MAX_DELAY_SEC = 480   # 10 min maximum between emails

LONG_BREAK_AFTER = 2  # take a long break after every 4 emails
LONG_BREAK_MIN   = 900   # 15 min
LONG_BREAK_MAX   = 1800  # 30 min

MAX_RETRIES = 3
RETRY_WAIT_MIN = 45
RETRY_WAIT_MAX = 120

# ================================================================
# 📁  LOG + STATE FILES — auto created, do not change
# ================================================================
SENT_LOG_FILE    = "sent_log.csv"
FAILED_FILE      = "failed_emails.txt"
DO_NOT_SEND_FILE = "do_not_send.txt"
STATE_FILE       = "send_state.json"
PROGRESS_FILE    = "csv_progress.json"  # tracks which CSV row to resume from

# ================================================================
# 🔌  SMTP SETTINGS — Hostinger SSL, do not change
# ================================================================
SMTP_HOST = "smtp.hostinger.com"
SMTP_PORT = 465

# ================================================================
# 📅  DAY DETECTION
# ================================================================
def get_day():
    start = datetime.strptime(WARMUP_START_DATE, "%Y-%m-%d").date()
    days  = (date.today() - start).days
    return max(1, min(28, days + 1))

def get_daily_limit():
    day = get_day()
    return int(4 + round((day - 1) * 96 / 27))

# ================================================================
# 💾  DAILY STATE  (resets every midnight)
# ================================================================
def load_daily_state():
    today = date.today().isoformat()
    if os.path.exists(STATE_FILE):
        with open(STATE_FILE) as f:
            s = json.load(f)
        if s.get("date") == today:
            return s
    # new day
    return {"date": today, "sent": 0}

def save_daily_state(s):
    with open(STATE_FILE, "w") as f:
        json.dump(s, f)

# ================================================================
# 📌  CSV PROGRESS  (remembers which row to continue from)
# ================================================================
def load_progress():
    if os.path.exists(PROGRESS_FILE):
        with open(PROGRESS_FILE) as f:
            return json.load(f)
    return {"last_index": 0}

def save_progress(index):
    with open(PROGRESS_FILE, "w") as f:
        json.dump({"last_index": index}, f)

# ================================================================
# 📝  LOGGING
# ================================================================
def log_send(name, email, subject, status, reason=""):
    exists = os.path.exists(SENT_LOG_FILE)
    with open(SENT_LOG_FILE, "a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if not exists:
            w.writerow(["Time", "Name", "Email", "Subject", "Status", "Reason"])
        w.writerow([datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                    name, email, subject, status, reason])

# ================================================================
# 📂  LOAD SUPPRESSION LISTS
# ================================================================
def load_set(filepath):
    if not os.path.exists(filepath):
        return set()
    with open(filepath, encoding="utf-8") as f:
        return {line.strip().lower() for line in f if line.strip()}

def add_to_failed(email):
    with open(FAILED_FILE, "a", encoding="utf-8") as f:
        f.write(email.lower().strip() + "\n")

# ================================================================
# ✅  EMAIL VALIDATION
# ================================================================
def is_valid_email(email):
    if not email:
        return False
    return bool(re.match(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$", email))

# ================================================================
# 📂  LOAD CSV CONTACTS
# ================================================================
def load_contacts():
    contacts = []
    with open(CSV_FILE_PATH, newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        if not reader.fieldnames or not {"Name", "Email"}.issubset(set(reader.fieldnames)):
            raise ValueError("CSV must have columns: Name, Email")
        for i, row in enumerate(reader):
            name  = (row.get("Name")  or "").strip()
            email = (row.get("Email") or "").strip()
            if not name or not is_valid_email(email):
                continue
            contacts.append({"index": i, "Name": name, "Email": email})
    return contacts

# ================================================================
# 🤖  GROQ — GENERATE UNIQUE EMAIL
#     Called fresh for EVERY recipient → always different
# ================================================================
def generate_email(recipient_name):
    client = Groq(api_key=GROQ_API_KEY)

    # Random style so every email sounds different
    styles = [
        "warm and friendly",
        "professional and concise",
        "cheerful and upbeat",
        "thoughtful and genuine",
        "simple and sincere",
        "casual and conversational",
        "polite and respectful",
    ]
    # Random topic so content is different
    topics = [
        "a general friendly greeting and check-in",
        "sharing a positive thought for their day",
        "a warm introduction from Darsh at Advait Lab",
        "a simple hello and hoping they are doing well",
        "a brief note to stay in touch",
        "a genuine message wishing them a great week",
        "a short personal note about connecting",
    ]

    style = random.choice(styles)
    topic = random.choice(topics)

    prompt = f"""Write a short plain-text email to {recipient_name}.

Topic: {topic}
Style: {style}
Length: 60 to 90 words only
Tone: human, genuine, natural

STRICT RULES:
- Write ONLY the email body — no subject line, no "Here is the email:" preamble
- Address {recipient_name} by name naturally in the email
- No sales language, no offers, no promotions, no hype
- No spam trigger words like: guaranteed, limited time, act now, free offer, click here, unsubscribe
- No HTML, no bullet points — plain text paragraphs only
- Do NOT mention Advait Lab services or try to sell anything
- Sound like a real human wrote this, not a template
- End EXACTLY with these 3 lines (no changes):

Best regards,
{MY_NAME}
{COMPANY} | {WEBSITE}"""

    resp = client.chat.completions.create(
        model=GROQ_MODEL,
        messages=[
            {"role": "system", "content": "You write short, genuine, human-sounding plain-text emails. Never use marketing language."},
            {"role": "user",   "content": prompt}
        ],
        temperature=1.0,   # max variety — different every time
        max_tokens=250,
    )
    return resp.choices[0].message.content.strip()

# ================================================================
# 📝  GENERATE SUBJECT  (unique per send)
# ================================================================
SUBJECT_TEMPLATES = [
    "Hello {name}",
    "Hi {name}, just reaching out",
    "Checking in, {name}",
    "A quick note for you, {name}",
    "Hope you are well, {name}",
    "Touching base, {name}",
    "Hi {name}",
    "Thinking of you, {name}",
    "A short message for {name}",
    "Just saying hello, {name}",
    "Hope this finds you well, {name}",
    "Quick note your way, {name}",
]

def get_subject(name):
    return random.choice(SUBJECT_TEMPLATES).replace("{name}", name)

# ================================================================
# 🔌  SMTP CONNECT  (SSL on port 465)
# ================================================================
def smtp_connect():
    server = smtplib.SMTP_SSL(SMTP_HOST, SMTP_PORT, timeout=60)
    server.ehlo()
    server.login(MY_EMAIL, MY_PASSWORD)
    return server

# ================================================================
# 📤  SEND ONE EMAIL  (with retry)
# ================================================================
def send_email(to_email, subject, body):
    last_err = ""
    for attempt in range(1, MAX_RETRIES + 2):
        server = None
        try:
            print(f"  🔌 SMTP connect (attempt {attempt})...")
            server = smtp_connect()

            msg = MIMEMultipart("alternative")
            msg["From"]       = f"{MY_NAME} | {COMPANY} <{MY_EMAIL}>"
            msg["To"]         = to_email
            msg["Subject"]    = subject
            msg["X-Priority"] = "3"   # normal — not urgent

            msg.attach(MIMEText(body, "plain", "utf-8"))

            server.sendmail(MY_EMAIL, to_email, msg.as_string())
            print(f"  ✅ Delivered → {to_email}")
            return True, ""

        except smtplib.SMTPAuthenticationError as e:
            print(f"  ❌ AUTH FAILED — check MY_PASSWORD: {e}")
            raise

        except smtplib.SMTPRecipientsRefused as e:
            last_err = str(e)
            print(f"  ❌ Recipient refused (permanent): {last_err}")
            return False, last_err   # do not retry permanent errors

        except Exception as e:
            last_err = str(e)
            print(f"  ❌ Attempt {attempt} failed: {last_err}")
            if attempt <= MAX_RETRIES:
                w = random.uniform(RETRY_WAIT_MIN, RETRY_WAIT_MAX)
                print(f"  ⏳ Retrying in {w:.0f}s...")
                time.sleep(w)

        finally:
            if server:
                try: server.quit()
                except: pass

    return False, last_err

# ================================================================
# ⏱️  DELAY BETWEEN EMAILS  (humanised)
# ================================================================
def get_delay(sent_count):
    delay = random.uniform(MIN_DELAY_SEC, MAX_DELAY_SEC)
    if sent_count > 0 and sent_count % LONG_BREAK_AFTER == 0:
        extra = random.uniform(LONG_BREAK_MIN, LONG_BREAK_MAX)
        delay += extra
        print(f"  ☕ Long break: {(delay/60):.1f} min (after {sent_count} emails)...")
    else:
        print(f"  ⏳ Next email in {(delay/60):.1f} min...")
    return delay

# ================================================================
# 🚀  MAIN
# ================================================================
def main():
    # ── Credential guard ──
    if not MY_PASSWORD:
        print("❌ Fill in MY_PASSWORD before running.")
        return
    if not GROQ_API_KEY:
        print("❌ Fill in GROQ_API_KEY before running.")
        return

    # ── State + schedule ──
    daily_state = load_daily_state()
    sent_today  = daily_state["sent"]
    day         = get_day()
    limit       = get_daily_limit()
    progress    = load_progress()
    resume_from = progress["last_index"]

    print("=" * 55)
    print("  📧  HOSTINGER SENDER — GROQ AI + CSV")
    print("=" * 55)
    print(f"  Account   : {MY_EMAIL}")
    print(f"  Day       : {day} of 28  (limit: {limit}/day)")
    print(f"  Sent today: {sent_today}/{limit}")
    print(f"  CSV resume: from row {resume_from + 1}")
    print()

    if sent_today >= limit:
        print(f"✅ Daily limit of {limit} reached. Come back tomorrow.")
        return

    # ── Load contacts ──
    try:
        all_contacts = load_contacts()
    except Exception as e:
        print(f"❌ CSV error: {e}")
        return

    if not all_contacts:
        print("⚠️  No valid contacts in CSV.")
        return

    # ── Load suppression lists ──
    failed    = load_set(FAILED_FILE)
    do_not_send = load_set(DO_NOT_SEND_FILE)

    # ── Filter valid contacts ──
    valid_contacts = []
    for c in all_contacts:
        el = c["Email"].lower()
        if el in failed:
            print(f"  ⏭️  Skip (failed list): {c['Email']}")
            continue
        if el in do_not_send:
            print(f"  ⏭️  Skip (do-not-send): {c['Email']}")
            continue
        valid_contacts.append(c)

    valid_count = len(valid_contacts)
    if valid_count == 0:
        print("⚠️  No contacts left. All CSV rows are suppressed.")
        return

    to_send_now = limit - sent_today
    print(f"  📋 Total valid contacts : {valid_count}")
    print(f"  🎯 Sending today        : {to_send_now}")
    print()

    # Find where to resume within valid_contacts array
    start_list_idx = 0
    for i, c in enumerate(valid_contacts):
        if c["index"] >= resume_from:
            start_list_idx = i
            break

    sent_this_run  = 0
    fail_count     = 0
    curr_idx       = start_list_idx
    last_csv_index = resume_from

    try:
        while sent_this_run < to_send_now:
            if valid_count <= 0:
                print("⚠️  No valid contacts left. Stopping.")
                break

            if fail_count >= 3:
                print("🚫 3 consecutive failures — stopping to protect account.")
                break

            if curr_idx >= len(valid_contacts):
                curr_idx = 0
            
            contact = valid_contacts[curr_idx]
            el = contact["Email"].lower()
            if el in failed:
                curr_idx += 1
                continue

            name     = contact["Name"]
            to_email = contact["Email"]
            csv_idx  = contact["index"]

            print(f"\n{'─'*55}")
            print(f"  👤 {name} <{to_email}>")

            # ── Generate unique AI email body ──
            try:
                print(f"  🤖 Generating email with Groq...")
                body = generate_email(name)
            except Exception as e:
                print(f"  ❌ Groq failed: {e}. Skipping.")
                continue

            subject = get_subject(name)
            print(f"  📝 Subject: {subject}")

            # ── Send ──
            success, err = send_email(to_email, subject, body)

            if success:
                sent_this_run  += 1
                sent_today     += 1
                fail_count      = 0
                last_csv_index  = csv_idx + 1
                curr_idx       += 1

                daily_state["sent"] = sent_today
                save_daily_state(daily_state)
                save_progress(last_csv_index)
                log_send(name, to_email, subject, "SENT")

                print(f"  📊 Today: {sent_today}/{limit} | CSV row: {csv_idx + 1}")

                # Delay before next email
                if sent_this_run < to_send_now:
                    delay = get_delay(sent_this_run)
                    time.sleep(delay)

            else:
                fail_count += 1
                log_send(name, to_email, subject, "FAILED", err)
                last_csv_index = csv_idx + 1
                curr_idx += 1

                # Permanent bounce → suppress forever
                if any(code in err for code in ["550","551","552","553","554"]) or \
                   any(p in err.lower() for p in ["user unknown","mailbox unavailable","recipient rejected"]):
                    print(f"  📌 Permanent bounce → added to failed list")
                    add_to_failed(to_email)
                    failed.add(to_email.lower())
                    valid_count -= 1
                    save_progress(last_csv_index)
                else:
                    print(f"  ⚠️  Temporary error — will retry tomorrow")

                time.sleep(15)

    except KeyboardInterrupt:
        print("\n\n🛑 Stopped by user.")
        save_progress(last_csv_index)

    except smtplib.SMTPAuthenticationError:
        print("\n❌ Wrong password. Fix MY_PASSWORD and re-run.")
        return

    # ── Summary ──
    print()
    print("=" * 55)
    print(f"  ✅ Sent this run : {sent_this_run}")
    print(f"  📨 Total today   : {sent_today}/{limit}")
    print(f"  📌 Day           : {day} of 28")
    print(f"  📋 CSV position  : row {last_csv_index + 1} next run")
    if day < 28:
        print(f"  ⏳ ~{28-day} days left in warm-up ramp")
    else:
        print(f"  🎉 Day 28 — domain fully warmed up!")
    print("=" * 55)


if __name__ == "__main__":
    main()