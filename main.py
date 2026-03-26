import smtplib
import random
import time
import json
import os
import csv
from datetime import datetime
from email.mime.text import MIMEText
from email.utils import make_msgid
from dotenv import load_dotenv
from groq import Groq

# ==========================================================
# TIME HELPER
# ==========================================================

def now():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")

# ==========================================================
# LOAD ENV
# ==========================================================

load_dotenv(override=True)
GROQ_API_KEY = os.getenv("GROQ_API_KEY")

if not GROQ_API_KEY:
    raise ValueError("❌ GROQ_API_KEY not found in .env")

client = Groq(api_key=GROQ_API_KEY)

# ==========================================================
# CONFIG
# ==========================================================

SMTP_SERVER = "smtp.hostinger.com"
SMTP_PORT = 587

WARMUP_DAYS = 30
START_DAILY_LIMIT = 4
END_DAILY_LIMIT = 40

STATE_FILE = "warmup_state.json"
MESSAGE_LOG_FILE = "message_log.json"

# Delay between full cycles
MIN_CYCLE_SLEEP = 1800      # 30 min
MAX_CYCLE_SLEEP = 7200      # 2 hours

# Delay between individual sends
MIN_SEND_DELAY = 90         # 1.5 min
MAX_SEND_DELAY = 900        # 15 min

# Optional business-hour sending only (recommended)
SEND_START_HOUR = 8         # 08:00
SEND_END_HOUR = 20          # 20:00

SPAM_WORDS = [
    "free", "offer", "buy", "discount", "click here", "sale",
    "limited time", "act now", "guarantee", "winner", "urgent"
]

SUBJECTS = [
    "quick question",
    "small thing",
    "about that",
    "following up",
    "random thought",
    "one thing",
    "quick note",
    "tiny update",
    "about this",
    "just checking"
]

# ==========================================================
# FILE HELPERS
# ==========================================================

def load_json(path, default):
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    return default

def load_senders():
    if not os.path.exists("accounts.json"):
        raise FileNotFoundError("❌ accounts.json not found")

    with open("accounts.json", "r", encoding="utf-8") as f:
        senders = json.load(f)

    if not isinstance(senders, list) or not senders:
        raise ValueError("❌ accounts.json must contain a non-empty list")

    for i, sender in enumerate(senders):
        if "email" not in sender or "password" not in sender:
            raise ValueError(f"❌ Sender #{i+1} missing 'email' or 'password' in accounts.json")
        if "name" not in sender or not str(sender["name"]).strip():
            sender["name"] = sender["email"].split("@")[0]

    return senders

def load_receivers_from_book():
    if not os.path.exists("book.csv"):
        raise FileNotFoundError("❌ book.csv not found")

    receivers = []

    with open("book.csv", "r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)

        if reader.fieldnames is None:
            raise ValueError("❌ book.csv is empty or invalid")

        # Support exact user format: Email,Name
        # Also allow lowercase variants for safety
        normalized_map = {name.strip().lower(): name for name in reader.fieldnames}

        if "email" not in normalized_map:
            raise ValueError("❌ book.csv must contain 'Email' column")
        if "name" not in normalized_map:
            raise ValueError("❌ book.csv must contain 'Name' column")

        email_col = normalized_map["email"]
        name_col = normalized_map["name"]

        seen = set()

        for row in reader:
            email_val = (row.get(email_col) or "").strip()
            name_val = (row.get(name_col) or "").strip()

            if not email_val:
                continue

            email_lower = email_val.lower()
            if email_lower in seen:
                continue

            seen.add(email_lower)

            receivers.append({
                "email": email_val,
                "name": name_val if name_val else email_val.split("@")[0]
            })

    if not receivers:
        raise ValueError("❌ No receivers found in book.csv")

    return receivers

SENDERS = load_senders()
RECEIVERS = load_receivers_from_book()

state = load_json(STATE_FILE, {})
message_log = load_json(MESSAGE_LOG_FILE, {})

# ==========================================================
# STATE INIT
# ==========================================================

if "warmup_start_date" not in state:
    state["warmup_start_date"] = datetime.now().strftime("%Y-%m-%d")

if "daily_counts" not in state:
    state["daily_counts"] = {}

if "sent_pairs_today" not in state:
    state["sent_pairs_today"] = {}

if "receiver_history" not in state:
    state["receiver_history"] = {}

if "domain_daily_counts" not in state:
    state["domain_daily_counts"] = {}

# ==========================================================
# SAVE HELPERS
# ==========================================================

def save_state():
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=2)

def save_message_log():
    with open(MESSAGE_LOG_FILE, "w", encoding="utf-8") as f:
        json.dump(message_log, f, indent=2)

# ==========================================================
# WARMUP DAY / DAILY LIMIT
# ==========================================================

def get_warmup_day():
    start_date = datetime.strptime(state["warmup_start_date"], "%Y-%m-%d").date()
    today = datetime.now().date()
    day_num = (today - start_date).days + 1

    if day_num < 1:
        day_num = 1
    if day_num > WARMUP_DAYS:
        day_num = WARMUP_DAYS

    return day_num

def get_daily_limit(day_num):
    """
    Day 1 = 4
    Day 30 = 40
    Linear ramp
    """
    if day_num <= 1:
        return START_DAILY_LIMIT
    if day_num >= WARMUP_DAYS:
        return END_DAILY_LIMIT

    increment = (END_DAILY_LIMIT - START_DAILY_LIMIT) / (WARMUP_DAYS - 1)
    limit = START_DAILY_LIMIT + ((day_num - 1) * increment)
    return round(limit)

# ==========================================================
# DATE / KEY HELPERS
# ==========================================================

def today_str():
    return datetime.now().strftime("%Y-%m-%d")

def sender_domain(email_addr):
    return email_addr.split("@")[-1].lower()

def sender_key(sender):
    return sender["email"].lower()

def pair_key(sender_email, receiver_email):
    return f"{sender_email.lower()}__{receiver_email.lower()}"

# ==========================================================
# DAILY TRACKING
# ==========================================================

def ensure_sender_day(sender_email):
    today = today_str()
    sender_email = sender_email.lower()

    if sender_email not in state["daily_counts"]:
        state["daily_counts"][sender_email] = {}

    if today not in state["daily_counts"][sender_email]:
        state["daily_counts"][sender_email][today] = 0

def get_sent_today(sender_email):
    ensure_sender_day(sender_email)
    return state["daily_counts"][sender_email.lower()][today_str()]

def increment_sent_today(sender_email):
    ensure_sender_day(sender_email)
    state["daily_counts"][sender_email.lower()][today_str()] += 1

def can_send_today(sender_email, limit):
    return get_sent_today(sender_email) < limit

# ==========================================================
# DOMAIN DAILY TRACKING (IMPORTANT FOR MULTI-DOMAIN SAFETY)
# ==========================================================

def ensure_domain_day(domain):
    today = today_str()
    domain = domain.lower()

    if domain not in state["domain_daily_counts"]:
        state["domain_daily_counts"][domain] = {}

    if today not in state["domain_daily_counts"][domain]:
        state["domain_daily_counts"][domain][today] = 0

def get_domain_sent_today(domain):
    ensure_domain_day(domain)
    return state["domain_daily_counts"][domain.lower()][today_str()]

def increment_domain_sent_today(domain):
    ensure_domain_day(domain)
    state["domain_daily_counts"][domain.lower()][today_str()] += 1

def get_domain_limit(per_sender_limit, domain):
    """
    Simple domain cap:
    domain total = per_sender_limit * number of senders in same domain
    but add a safety buffer reduction in early warmup.
    """
    domain = domain.lower()
    same_domain_senders = [s for s in SENDERS if sender_domain(s["email"]) == domain]
    count = max(1, len(same_domain_senders))
    base = per_sender_limit * count

    # Safety: in first 10 days reduce domain total slightly
    day_num = get_warmup_day()
    if day_num <= 10:
        return max(count * START_DAILY_LIMIT, round(base * 0.85))
    return base

def can_domain_send(domain, per_sender_limit):
    domain_limit = get_domain_limit(per_sender_limit, domain)
    return get_domain_sent_today(domain) < domain_limit

# ==========================================================
# PAIR TRACKING
# ==========================================================

def ensure_pairs_today():
    today = today_str()
    if today not in state["sent_pairs_today"]:
        state["sent_pairs_today"][today] = []

def mark_pair_sent(sender_email, receiver_email):
    ensure_pairs_today()
    state["sent_pairs_today"][today_str()].append(pair_key(sender_email, receiver_email))

def pair_sent_today(sender_email, receiver_email):
    ensure_pairs_today()
    return pair_key(sender_email, receiver_email) in state["sent_pairs_today"][today_str()]

# ==========================================================
# RECEIVER HISTORY TRACKING
# ==========================================================

def ensure_receiver_history(receiver_email):
    receiver_email = receiver_email.lower()
    if receiver_email not in state["receiver_history"]:
        state["receiver_history"][receiver_email] = []

def log_receiver_hit(receiver_email, sender_email):
    receiver_email = receiver_email.lower()
    ensure_receiver_history(receiver_email)
    state["receiver_history"][receiver_email].append({
        "date": today_str(),
        "sender": sender_email.lower(),
        "time": now()
    })

    # Keep only last 200 entries
    state["receiver_history"][receiver_email] = state["receiver_history"][receiver_email][-200:]

def receiver_hits_today(receiver_email):
    receiver_email = receiver_email.lower()
    ensure_receiver_history(receiver_email)
    return sum(1 for x in state["receiver_history"][receiver_email] if x["date"] == today_str())

def receiver_received_from_sender_recently(receiver_email, sender_email, days=3):
    receiver_email = receiver_email.lower()
    sender_email = sender_email.lower()
    ensure_receiver_history(receiver_email)

    recent_entries = state["receiver_history"][receiver_email][-50:]
    matches = [x for x in recent_entries if x["sender"] == sender_email]
    return len(matches) > 0

# ==========================================================
# AI PROMPTS
# ==========================================================

EMAIL_PROMPT = """
You are a real person sending a natural email to someone you already know.

STRICT RULES:
- 45 to 95 words
- Human tone
- No sales
- No promotion
- No marketing
- No links
- No attachments
- No spammy words
- Avoid "hope you're doing well"
- Feels like a real inbox conversation
- Slightly casual
- Safe for Gmail / Outlook
- Can ask one simple question
- Plain text style

TYPE: {email_type}

SENDER NAME: {sender_name}
RECEIVER NAME: {receiver_name}

PREVIOUS CONTEXT (if any):
{previous_email}

OUTPUT:
Only the email body text.
"""

# ==========================================================
# AI GENERATION
# ==========================================================

def spam_score(text):
    lower = text.lower()
    return sum(word in lower for word in SPAM_WORDS)

def call_groq(prompt):
    response = client.chat.completions.create(
        model="llama-3.1-8b-instant",
        messages=[{"role": "user", "content": prompt}],
        temperature=0.85
    )
    return response.choices[0].message.content.strip()

def generate_email_ai(sender_name, receiver_name, email_type="new email", previous_email=""):
    prompt = EMAIL_PROMPT.format(
        sender_name=sender_name,
        receiver_name=receiver_name,
        email_type=email_type,
        previous_email=previous_email if previous_email else "None"
    )

    last_text = ""
    for _ in range(3):
        text = call_groq(prompt)
        last_text = text
        if spam_score(text) == 0:
            return text

    return last_text

# ==========================================================
# SUBJECT ENGINE
# ==========================================================

def get_subject():
    return random.choice(SUBJECTS)

# ==========================================================
# MESSAGE LOG
# ==========================================================

def init_sender_log(sender_email):
    sender_email = sender_email.lower()
    if sender_email not in message_log:
        message_log[sender_email] = []

def log_sent_message(sender_email, receiver_email, subject, body, message_id):
    sender_email = sender_email.lower()
    init_sender_log(sender_email)

    message_log[sender_email].append({
        "receiver": receiver_email,
        "subject": subject,
        "body": body,
        "message_id": message_id,
        "sent_at": now()
    })

    # Keep last 5000 messages max per sender
    if len(message_log[sender_email]) > 5000:
        message_log[sender_email] = message_log[sender_email][-5000:]

def get_recent_sent_to_receiver(sender_email, receiver_email, limit=3):
    sender_email = sender_email.lower()
    init_sender_log(sender_email)

    matches = [m for m in message_log[sender_email] if m["receiver"].lower() == receiver_email.lower()]
    return matches[-limit:] if matches else []

# ==========================================================
# SEND EMAIL
# ==========================================================

def send_email(sender, receiver_email, subject, body):
    print(f"[{now()}] 📤 Sending: {sender['email']} → {receiver_email}")
    print(f"[{now()}] 📝 Subject: {subject}")

    msg = MIMEText(body, _charset="utf-8")
    msg["Subject"] = subject
    msg["From"] = sender["email"]
    msg["To"] = receiver_email
    msg["Message-ID"] = make_msgid()

    try:
        with smtplib.SMTP(SMTP_SERVER, SMTP_PORT, timeout=30) as server:
            server.starttls()
            server.login(sender["email"], sender["password"])
            server.send_message(msg)

        print(f"[{now()}] ✅ Sent successfully")

        increment_sent_today(sender["email"])
        increment_domain_sent_today(sender_domain(sender["email"]))
        mark_pair_sent(sender["email"], receiver_email)
        log_receiver_hit(receiver_email, sender["email"])
        log_sent_message(sender["email"], receiver_email, subject, body, msg["Message-ID"])

        save_state()
        save_message_log()

        return True

    except Exception as e:
        print(f"[{now()}] ❌ Send error ({sender['email']} → {receiver_email}): {e}")
        return False

# ==========================================================
# BUSINESS HOUR CONTROL
# ==========================================================

def within_send_window():
    hour = datetime.now().hour
    return SEND_START_HOUR <= hour < SEND_END_HOUR

# ==========================================================
# RECEIVER SELECTION (IMPORTANT)
# ==========================================================

def get_safe_receivers_for_sender(sender):
    """
    Avoid:
    - same sender -> same receiver too often
    - same pair multiple times in same day
    - overloading one receiver too much in one day
    """
    candidates = []

    for receiver in RECEIVERS:
        if receiver["email"].lower() == sender["email"].lower():
            continue

        # avoid same pair more than once per day
        if pair_sent_today(sender["email"], receiver["email"]):
            continue

        # avoid hammering same receiver too much in one day
        # recommended max per receiver/day across all senders
        if receiver_hits_today(receiver["email"]) >= 8:
            continue

        # soft avoid if same sender mailed this receiver recently
        recent_same = receiver_received_from_sender_recently(receiver["email"], sender["email"], days=3)

        score = 0
        if recent_same:
            score += 5

        # less-hit receivers get priority
        score += receiver_hits_today(receiver["email"])

        candidates.append((score, receiver))

    candidates.sort(key=lambda x: x[0])

    # Return only receivers sorted by best score
    return [r for _, r in candidates]

# ==========================================================
# SEND LOGIC
# ==========================================================

def maybe_send_email(sender, per_sender_limit):
    sender_email = sender["email"]
    domain = sender_domain(sender_email)

    if not can_send_today(sender_email, per_sender_limit):
        print(f"[{now()}] ⚠️ Sender limit reached: {sender_email} ({get_sent_today(sender_email)}/{per_sender_limit})")
        return False

    if not can_domain_send(domain, per_sender_limit):
        domain_limit = get_domain_limit(per_sender_limit, domain)
        print(f"[{now()}] ⚠️ Domain limit reached: {domain} ({get_domain_sent_today(domain)}/{domain_limit})")
        return False

    safe_receivers = get_safe_receivers_for_sender(sender)

    if not safe_receivers:
        print(f"[{now()}] ⚠️ No safe receivers left right now for {sender_email}")
        return False

    # Pick from top few best candidates for randomness
    top_pool = safe_receivers[:min(5, len(safe_receivers))]
    receiver = random.choice(top_pool)

    recent = get_recent_sent_to_receiver(sender_email, receiver["email"], limit=2)
    previous_email = recent[-1]["body"] if recent else ""

    email_type = "new email" if not previous_email else "follow-up email"

    body = generate_email_ai(
        sender_name=sender["name"],
        receiver_name=receiver["name"],
        email_type=email_type,
        previous_email=previous_email
    )

    subject = get_subject()

    sent_ok = send_email(sender, receiver["email"], subject, body)
    return sent_ok

# ==========================================================
# STATUS
# ==========================================================

def print_status():
    day_num = get_warmup_day()
    per_sender_limit = get_daily_limit(day_num)

    print("\n" + "=" * 90)
    print(f"[{now()}] 📊 STATUS")
    print(f"[{now()}] Warmup day: {day_num}/{WARMUP_DAYS}")
    print(f"[{now()}] Daily limit per sender: {per_sender_limit}")
    print(f"[{now()}] Total senders: {len(SENDERS)}")
    print(f"[{now()}] Total receivers: {len(RECEIVERS)}")
    print("-" * 90)

    for sender in SENDERS:
        s_email = sender["email"]
        s_domain = sender_domain(s_email)
        s_sent = get_sent_today(s_email)
        d_sent = get_domain_sent_today(s_domain)
        d_limit = get_domain_limit(per_sender_limit, s_domain)

        print(f"[{now()}] {s_email} | Sender: {s_sent}/{per_sender_limit} | Domain({s_domain}): {d_sent}/{d_limit}")

    print("=" * 90 + "\n")

# ==========================================================
# RUN NETWORK CYCLE
# ==========================================================

def run_network_cycle():
    day_num = get_warmup_day()
    per_sender_limit = get_daily_limit(day_num)

    print("=" * 90)
    print(f"[{now()}] 🚀 WARMUP DAY {day_num}/{WARMUP_DAYS}")
    print(f"[{now()}] 📈 DAILY LIMIT PER SENDER: {per_sender_limit}")
    print("=" * 90)

    # Shuffle sender order each cycle
    senders_shuffled = SENDERS[:]
    random.shuffle(senders_shuffled)

    sends_this_cycle = 0

    for sender in senders_shuffled:
        # 70% chance to attempt in a cycle if not yet at limit
        # helps spread sending across time instead of all-at-once
        if random.random() < 0.70:
            sent_ok = maybe_send_email(sender, per_sender_limit)

            if sent_ok:
                sends_this_cycle += 1
                delay = random.randint(MIN_SEND_DELAY, MAX_SEND_DELAY)
                print(f"[{now()}] ⏳ Next send delay: {delay}s (~{round(delay/60, 2)} min)")
                time.sleep(delay)

    print(f"[{now()}] ✅ Cycle finished | Sent this cycle: {sends_this_cycle}")

# ==========================================================
# MAIN LOOP
# ==========================================================

if __name__ == "__main__":
    print(f"[{now()}] 🔥 Multi-domain warmup started")
    print(f"[{now()}] 📂 Senders loaded: {len(SENDERS)}")
    print(f"[{now()}] 📘 Receivers loaded from book.csv: {len(RECEIVERS)}")

    while True:
        try:
            # Send only during business hours
            if not within_send_window():
                print(f"[{now()}] 🌙 Outside send window ({SEND_START_HOUR}:00-{SEND_END_HOUR}:00). Sleeping 15 min...\n")
                time.sleep(900)
                continue

            print_status()
            run_network_cycle()
            save_state()
            save_message_log()

            sleep_time = random.randint(MIN_CYCLE_SLEEP, MAX_CYCLE_SLEEP)
            print(f"[{now()}] 😴 Sleeping {sleep_time}s (~{round(sleep_time/60, 2)} min)\n")
            time.sleep(sleep_time)

        except KeyboardInterrupt:
            print(f"\n[{now()}] 🛑 Stopped by user")
            save_state()
            save_message_log()
            break

        except Exception as e:
            print(f"[{now()}] ❌ Main loop error: {e}")
            save_state()
            save_message_log()
            time.sleep(300)