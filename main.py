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
import threading
from datetime import datetime, date
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from dotenv import load_dotenv
load_dotenv(override=True)
from groq import Groq


GROQ_API_KEY = os.getenv("GROQ_API_KEY")
ACCOUNTS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "accounts.json")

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
# 📁  LOG + STATE FILES — stored in logs/ subfolder
# ================================================================
FAILED_FILE      = "failed_emails.txt"
DO_NOT_SEND_FILE = "do_not_send.txt"

_LOGS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "logs")
os.makedirs(_LOGS_DIR, exist_ok=True)

def _safe(email):
    return re.sub(r'[^\w@._-]', '_', email)

def STATE_FILE(email):    return os.path.join(_LOGS_DIR, f"state_{_safe(email)}.json")
def PROGRESS_FILE(email): return os.path.join(_LOGS_DIR, f"progress_{_safe(email)}.json")
def SENT_LOG_FILE(email): return os.path.join(_LOGS_DIR, f"sent_log_{_safe(email)}.csv")

# ================================================================
# 🔌  SMTP SETTINGS — Hostinger SSL, do not change
# ================================================================
SMTP_HOST = "smtp.hostinger.com"
SMTP_PORT = 465

# ================================================================
# 📂  LOAD ACCOUNTS
# ================================================================
def load_accounts():
    with open(ACCOUNTS_FILE, encoding="utf-8") as f:
        accounts = json.load(f)
    required = {"email", "password", "warmup_start_date"}
    for i, acc in enumerate(accounts):
        missing = required - set(acc.keys())
        if missing:
            raise ValueError(f"Account #{i+1} missing: {missing}")
    return accounts

# ================================================================
# 📅  DAY DETECTION
# ================================================================
def get_day(warmup_start_date):
    start = datetime.strptime(warmup_start_date, "%Y-%m-%d").date()
    days  = (date.today() - start).days
    return max(1, min(28, days + 1))

def get_daily_limit(warmup_start_date):
    day = get_day(warmup_start_date)
    return int(4 + round((day - 1) * 96 / 27))

# ================================================================
# 💾  DAILY STATE  (resets every midnight, per account)
# ================================================================
def load_daily_state(email):
    today = date.today().isoformat()
    sf = STATE_FILE(email)
    if os.path.exists(sf):
        with open(sf) as f:
            s = json.load(f)
        if s.get("date") == today:
            return s
    return {"date": today, "sent": 0}

def save_daily_state(email, s):
    with open(STATE_FILE(email), "w") as f:
        json.dump(s, f)

# ================================================================
# 📌  CSV PROGRESS  (per account)
# ================================================================
def load_progress(email):
    pf = PROGRESS_FILE(email)
    if os.path.exists(pf):
        with open(pf) as f:
            return json.load(f)
    return {"last_index": 0}

def save_progress(email, index):
    with open(PROGRESS_FILE(email), "w") as f:
        json.dump({"last_index": index}, f)

# ================================================================
# 📝  LOGGING (per account)
# ================================================================
def log_send(acc_email, name, email, subject, status, reason=""):
    logfile = SENT_LOG_FILE(acc_email)
    exists = os.path.exists(logfile)
    with open(logfile, "a", newline="", encoding="utf-8") as f:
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
def generate_email(recipient_name, my_name, company, website):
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
        f"a warm introduction from {my_name} at {company}",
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
- Do NOT mention {company} services or try to sell anything
- Sound like a real human wrote this, not a template
- End EXACTLY with these 3 lines (no changes):

Best regards,
{my_name}
{company} | {website}"""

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
# 🔌  SMTP CONNECT (per account)
# ================================================================
def smtp_connect(my_email, my_password):
    server = smtplib.SMTP_SSL(SMTP_HOST, SMTP_PORT, timeout=60)
    server.ehlo()
    server.login(my_email, my_password)
    return server


# ================================================================
# 🚀  RUN ONE ACCOUNT (called in its own thread)
# ================================================================
def run_account(account, all_contacts, failed, do_not_send):
    MY_EMAIL    = account["email"]
    MY_PASSWORD = account["password"]
    MY_NAME     = account.get("name",    "Darsh")
    COMPANY     = account.get("company", "Advait Lab")
    WEBSITE     = account.get("website", "https://advaitlab.cloud")
    start_date  = account["warmup_start_date"]

    if not MY_PASSWORD:
        print(f"[{MY_EMAIL}] ❌ No password set. Skipping.")
        return

    # ── State + schedule ──
    daily_state = load_daily_state(MY_EMAIL)
    sent_today  = daily_state["sent"]
    day         = get_day(start_date)
    limit       = get_daily_limit(start_date)
    progress    = load_progress(MY_EMAIL)
    resume_from = progress["last_index"]

    print("=" * 55)
    print(f"  📧  ACCOUNT: {MY_EMAIL}")
    print("=" * 55)
    print(f"  Day       : {day} of 28  (limit: {limit}/day)")
    print(f"  Sent today: {sent_today}/{limit}")
    print(f"  CSV resume: from row {resume_from + 1}")
    print()

    if sent_today >= limit:
        print(f"[{MY_EMAIL}] ✅ Daily limit of {limit} reached. Skipping.")
        return

    # ── Filter valid contacts ──
    valid_contacts = []
    for c in all_contacts:
        el = c["Email"].lower()
        if el in failed or el in do_not_send:
            continue
        valid_contacts.append(c)

    valid_count = len(valid_contacts)
    if valid_count == 0:
        print(f"[{MY_EMAIL}] ⚠️  No contacts left.")
        return

    to_send_now = limit - sent_today
    print(f"  📋 Total valid contacts : {valid_count}")
    print(f"  🎯 Sending today        : {to_send_now}")
    print()

    # Find where to resume
    start_list_idx = 0
    for i, c in enumerate(valid_contacts):
        if c["index"] >= resume_from:
            start_list_idx = i
            break

    sent_this_run  = 0
    fail_count     = 0
    curr_idx       = start_list_idx
    last_csv_index = resume_from

    def _smtp_connect():
        return smtp_connect(MY_EMAIL, MY_PASSWORD)

    def _send_email(to_email, subject, body):
        last_err = ""
        for attempt in range(1, MAX_RETRIES + 2):
            server = None
            try:
                print(f"  [{MY_EMAIL}] 🔌 SMTP connect (attempt {attempt})...")
                server = _smtp_connect()
                msg = MIMEMultipart("alternative")
                msg["From"]       = f"{MY_NAME} | {COMPANY} <{MY_EMAIL}>"
                msg["To"]         = to_email
                msg["Subject"]    = subject
                msg["X-Priority"] = "3"
                msg.attach(MIMEText(body, "plain", "utf-8"))
                server.sendmail(MY_EMAIL, to_email, msg.as_string())
                print(f"  [{MY_EMAIL}] ✅ Delivered → {to_email}")
                return True, ""
            except smtplib.SMTPAuthenticationError as e:
                print(f"  [{MY_EMAIL}] ❌ AUTH FAILED: {e}")
                raise
            except smtplib.SMTPRecipientsRefused as e:
                last_err = str(e)
                print(f"  [{MY_EMAIL}] ❌ Recipient refused: {last_err}")
                return False, last_err
            except Exception as e:
                last_err = str(e)
                print(f"  [{MY_EMAIL}] ❌ Attempt {attempt} failed: {last_err}")
                if attempt <= MAX_RETRIES:
                    w = random.uniform(RETRY_WAIT_MIN, RETRY_WAIT_MAX)
                    print(f"  [{MY_EMAIL}] ⏳ Retrying in {w:.0f}s...")
                    time.sleep(w)
            finally:
                if server:
                    try: server.quit()
                    except: pass
        return False, last_err

    try:
        while sent_this_run < to_send_now:
            if valid_count <= 0:
                print(f"[{MY_EMAIL}] ⚠️  No valid contacts left. Stopping.")
                break

            if fail_count >= 3:
                print(f"[{MY_EMAIL}] 🚫 3 consecutive failures — stopping.")
                break

            if curr_idx >= len(valid_contacts):
                curr_idx = 0

            contact  = valid_contacts[curr_idx]
            el       = contact["Email"].lower()
            if el in failed:
                curr_idx += 1
                continue

            name     = contact["Name"]
            to_email = contact["Email"]
            csv_idx  = contact["index"]

            print(f"\n{'─'*55}")
            print(f"  [{MY_EMAIL}] 👤 {name} <{to_email}>")

            # ── Generate unique AI email body ──
            try:
                print(f"  [{MY_EMAIL}] 🤖 Generating email with Groq...")
                body = generate_email(name, MY_NAME, COMPANY, WEBSITE)
            except Exception as e:
                print(f"  [{MY_EMAIL}] ❌ Groq failed: {e}. Skipping.")
                curr_idx += 1
                continue

            subject = get_subject(name)
            print(f"  [{MY_EMAIL}] 📝 Subject: {subject}")

            success, err = _send_email(to_email, subject, body)

            if success:
                sent_this_run  += 1
                sent_today     += 1
                fail_count      = 0
                last_csv_index  = csv_idx + 1
                curr_idx       += 1

                daily_state["sent"] = sent_today
                save_daily_state(MY_EMAIL, daily_state)
                save_progress(MY_EMAIL, last_csv_index)
                log_send(MY_EMAIL, name, to_email, subject, "SENT")

                print(f"  [{MY_EMAIL}] 📊 Today: {sent_today}/{limit} | CSV row: {csv_idx + 1}")

                if sent_this_run < to_send_now:
                    delay = get_delay(sent_this_run)
                    time.sleep(delay)

            else:
                fail_count += 1
                log_send(MY_EMAIL, name, to_email, subject, "FAILED", err)
                last_csv_index = csv_idx + 1
                curr_idx += 1

                if any(code in err for code in ["550","551","552","553","554"]) or \
                   any(p in err.lower() for p in ["user unknown","mailbox unavailable","recipient rejected"]):
                    print(f"  [{MY_EMAIL}] 📌 Permanent bounce → added to failed list")
                    add_to_failed(to_email)
                    failed.add(to_email.lower())
                    valid_count -= 1
                    save_progress(MY_EMAIL, last_csv_index)
                else:
                    print(f"  [{MY_EMAIL}] ⚠️  Temporary error — will retry tomorrow")

                time.sleep(15)

    except KeyboardInterrupt:
        print(f"\n[{MY_EMAIL}] 🛑 Stopped.")
        save_progress(MY_EMAIL, last_csv_index)

    except smtplib.SMTPAuthenticationError:
        print(f"\n[{MY_EMAIL}] ❌ Wrong password. Fix accounts.json and re-run.")
        return

    # ── Summary ──
    print()
    print("=" * 55)
    print(f"  [{MY_EMAIL}]")
    print(f"  ✅ Sent this run : {sent_this_run}")
    print(f"  📨 Total today   : {sent_today}/{limit}")
    print(f"  📌 Day           : {day} of 28")
    print(f"  📋 CSV position  : row {last_csv_index + 1} next run")
    if day < 28:
        print(f"  ⏳ ~{28-day} days left in warm-up ramp")
    else:
        print(f"  🎉 Day 28 — {MY_EMAIL} fully warmed up!")
    print("=" * 55)


# ================================================================
# 🚀  MAIN — runs all accounts in parallel threads
# ================================================================
def main():
    if not GROQ_API_KEY:
        print("❌ GROQ_API_KEY missing in .env")
        return

    # Load accounts
    try:
        accounts = load_accounts()
    except Exception as e:
        print(f"❌ accounts.json error: {e}")
        return

    # Load shared CSV contacts once
    try:
        all_contacts = load_contacts()
    except Exception as e:
        print(f"❌ CSV error: {e}")
        return

    if not all_contacts:
        print("⚠️  No valid contacts in CSV.")
        return

    # Load shared suppression lists once
    failed      = load_set(FAILED_FILE)
    do_not_send = load_set(DO_NOT_SEND_FILE)

    print()
    print("=" * 55)
    print("  🚀  MULTI-ACCOUNT WARM-UP — PARALLEL")
    print(f"  📂  Accounts : {len(accounts)}")
    print(f"  📋  Contacts : {len(all_contacts)}")
    print("=" * 55)

    # Start one thread per account — all run at the same time
    threads = []
    for account in accounts:
        t = threading.Thread(
            target=run_account,
            args=(account, all_contacts, failed, do_not_send),
            daemon=True
        )
        threads.append(t)
        t.start()
        print(f"  ▶ Started thread for: {account['email']}")

    # Wait for all threads to finish
    try:
        for t in threads:
            t.join()
    except KeyboardInterrupt:
        print("\n\n🛑 Interrupted. Threads will finish current email then stop.")

    print()
    print("=" * 55)
    print("  🏁  ALL ACCOUNTS DONE")
    print("=" * 55)


if __name__ == "__main__":
    main()