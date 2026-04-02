import smtplib
import random
import time
import json
import os
import csv
import sys
import re
from datetime import datetime
from email.mime.text import MIMEText
from email.utils import make_msgid
from dotenv import load_dotenv
from groq import Groq
from imap_utils import check_email_placement


LOCK_FILE = "warmup.lock"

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

# CHANGED: 35 days target
WARMUP_DAYS = 35
START_DAILY_LIMIT = 4
END_DAILY_LIMIT = 40

STATE_FILE = "warmup_state.json"
MESSAGE_LOG_FILE = "message_log.json"

# Delay between full cycles
MIN_CYCLE_SLEEP = 60      # 1 min
MAX_CYCLE_SLEEP = 120      # 2 min              

# Delay between individual sends (normal delay inside a batch of 4)
MIN_SEND_DELAY = 90         # 1.5 min
MAX_SEND_DELAY = 600        # 10 min

# CHANGED: long break after every 4 sends
LONG_BREAK_AFTER_EVERY = 4
MIN_LONG_BREAK = 1800       # 30 min
MAX_LONG_BREAK = 2000      # 2 hours

# Optional business-hour sending only (recommended)
SEND_START_HOUR = 8         # 08:00
SEND_END_HOUR = 20          # 20:00

SPAM_WORDS = [
    "free", "offer", "buy", "discount", "click here", "sale",
    "limited time", "act now", "guarantee", "winner", "urgent",
    "amazing", "secret", "profit", "credit", "cheap", "risk-free",
    "apply now", "order now", "special promotion", "winner", "congratulations"
]

SUBJECTS = [
    "Saturday brunch?",
    "About the park plan",
    "Checking Saturday timing",
    "That brunch place downtown",
    "Quick thought on Sunday",
    "Weather looks nice Saturday"
]

# ==========================================================
# REPLY / CONVERSATION LOGS (MERGED FROM record_reply.py)
# ==========================================================

LOGS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "logs")
os.makedirs(LOGS_DIR, exist_ok=True)

def _safe(email):
    return re.sub(r'[^\w@._-]', '_', email)

def convo_file(recv_email):
    return os.path.join(LOGS_DIR, f"convo_{_safe(recv_email)}.json")

def record_response(recv_email: str, response_text: str):
    """Store a recipient's reply so next email will be a contextual follow-up."""
    cf = convo_file(recv_email)
    if os.path.exists(cf):
        with open(cf, "r", encoding="utf-8") as f:
            convo = json.load(f)
    else:
        convo = {"emails_sent": 0}

    convo["last_response"] = datetime.now().isoformat()
    convo["response_text"] = response_text.strip()

    with open(cf, "w", encoding="utf-8") as f:
        json.dump(convo, f, indent=2)

def view_convo(recv_email: str):
    """View conversation history for a recipient."""
    cf = convo_file(recv_email)
    if not os.path.exists(cf):
        return
    with open(cf, "r", encoding="utf-8") as f:
        convo = json.load(f)

    print(f"\n{recv_email}")
    print(f"Emails sent: {convo.get('emails_sent', 0)}")
    print(f"Last reply: {convo.get('last_response', 'None')}")
    if convo.get("response_text"):
        print(f"Reply text: {convo['response_text'][:200]}...")



def acquire_lock():
    if os.path.exists(LOCK_FILE):
        try:
            with open(LOCK_FILE, "r", encoding="utf-8") as f:
                old_pid = f.read().strip()
        except:
            old_pid = "unknown"

        print(f"❌ Script already running (PID: {old_pid}). Close old process first.")
        sys.exit(1)

    with open(LOCK_FILE, "w", encoding="utf-8") as f:
        f.write(str(os.getpid()))

def release_lock():
    if os.path.exists(LOCK_FILE):
        try:
            os.remove(LOCK_FILE)
        except:
            pass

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

SENDERS = []
RECEIVERS = []
state = {}
message_log = {}

def load_data():
    global SENDERS, RECEIVERS, state, message_log
    SENDERS = load_senders()
    RECEIVERS = load_receivers_from_book()
    state = load_json(STATE_FILE, {})
    message_log = load_json(MESSAGE_LOG_FILE, {})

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

    if "global_receiver_index" not in state:
        state["global_receiver_index"] = 0

    if "batch_counts" not in state:
        state["batch_counts"] = {}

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

    # keep counting after 35 too, but cap limit at 40
    return day_num

def get_daily_limit(day_num):
    """
    Day 1 = 4
    Day 2 = 5
    Day 3 = 6
    ...
    Day 35 = 38
    Day 36 = 39
    Day 37+ = 40 (cap)

    NOTE:
    If you strictly want "increase by 1 every day" starting from 4,
    then 40 is reached on day 37, not day 35.
    This function follows your "increase by 1 per day" rule exactly.
    """

    limit = START_DAILY_LIMIT + (day_num - 1)
    if limit > END_DAILY_LIMIT:
        limit = END_DAILY_LIMIT
    return limit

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
# BATCH TRACKING (LONG BREAK AFTER EVERY 4 SENDS)
# ==========================================================

def ensure_batch_day(sender_email):
    today = today_str()
    sender_email = sender_email.lower()

    if sender_email not in state["batch_counts"]:
        state["batch_counts"][sender_email] = {}

    if today not in state["batch_counts"][sender_email]:
        state["batch_counts"][sender_email][today] = 0

def get_batch_count(sender_email):
    ensure_batch_day(sender_email)
    return state["batch_counts"][sender_email.lower()][today_str()]

def increment_batch_count(sender_email):
    ensure_batch_day(sender_email)
    state["batch_counts"][sender_email.lower()][today_str()] += 1

def reset_batch_count(sender_email):
    ensure_batch_day(sender_email)
    state["batch_counts"][sender_email.lower()][today_str()] = 0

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
Return the response in this exact format:
Subject: [A short, relevant, specific subject line 3-6 words]
[Email body text starts here]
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

    # Try up to 3 times to get a non-spammy result
    for _ in range(3):
        text = call_groq(prompt)
        
        # Check for spam score (content)
        if spam_score(text) > 0:
            continue 

        # Split Subject and Body
        if "Subject:" in text:
            try:
                # Split only on the first occurrence of "Subject:"
                parts = text.split("Subject:", 1)
                # The body is everything after the first line break following the subject
                body_subject_part = parts[1].strip()
                
                # Find the first newline to separate subject from body
                first_newline = body_subject_part.find("\n")
                
                if first_newline != -1:
                    subject = body_subject_part[:first_newline].strip()
                    body = body_subject_part[first_newline+1:].strip()
                    return subject, body
                else:
                    # Fallback if formatting is weird
                    return "Following up", body_subject_part
            except Exception:
                continue
        
        # Fallback if AI doesn't follow format
        return "quick question", text

    # Final fallback
    return "checking in", "Just wanted to see how you are doing."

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

def log_sent_message(sender_email, receiver_email, subject, body, message_id, placement="NOT_FOUND"):
    sender_email = sender_email.lower()
    init_sender_log(sender_email)
    
    message_log[sender_email].append({
        "receiver": receiver_email,
        "subject": subject,
        "body": body,
        "message_id": message_id,
        "placement": placement,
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

def get_smtp_session(sender):
    """Establish a fresh SMTP connection and login."""
    try:
        server = smtplib.SMTP(SMTP_SERVER, SMTP_PORT, timeout=20)
        server.starttls()
        server.login(sender["email"], sender["password"])
        return server
    except Exception as e:
        # Silently return None on failure
        return None

def send_email(sender, receiver_email, subject, body):
    # ONLY print sender -> receiver
    print(f"[{now()}] {sender['email']} -> {receiver_email}")

    msg = MIMEText(body, _charset="utf-8")
    msg["Subject"] = subject
    msg["From"] = sender["email"]
    msg["To"] = receiver_email
    msg["Reply-To"] = sender["email"]
    msg["Date"] = datetime.now().strftime("%a, %d %b %Y %H:%M:%S %z")
    msg["Message-ID"] = make_msgid()

    server = get_smtp_session(sender)
    if not server:
        return False

    try:
        with server:
            server.send_message(msg)

        increment_sent_today(sender["email"])
        increment_domain_sent_today(sender_domain(sender["email"]))
        mark_pair_sent(sender["email"], receiver_email)
        log_receiver_hit(receiver_email, sender["email"])
        # Placement Detection (New)
        print(f"[{now()}] Waiting 7s for placement check...")
        time.sleep(7)
        
        placement = "NOT_FOUND"
        receiver_acc = next((s for s in SENDERS if s["email"].lower() == receiver_email.lower()), None)
        
        if receiver_acc:
            print(f"[{now()}] Checking placement in {receiver_email}...")
            placement = check_email_placement(receiver_email, receiver_acc["password"], msg["Message-ID"])
            print(f"[{now()}] Result: {placement}")
        else:
            print(f"[{now()}] External receiver, skipping IMAP check.")

        log_sent_message(sender["email"], receiver_email, subject, body, msg["Message-ID"], placement)

        save_state()
        save_message_log()

        return True

    except Exception:
        return False

# ==========================================================
# BUSINESS HOUR CONTROL
# ==========================================================

def within_send_window():
    hour = datetime.now().hour
    return SEND_START_HOUR <= hour < SEND_END_HOUR

# ==========================================================
# SEQUENTIAL RECEIVER SELECTION (CHANGED)
# ==========================================================

def ensure_sender_receiver_index(sender_email):
    sender_email = sender_email.lower()
    if sender_email not in state["sender_receiver_index"]:
        state["sender_receiver_index"][sender_email] = 0

# ==========================================================
# GLOBAL SEQUENTIAL RECEIVER SELECTION (ROUND ROBIN)
# ==========================================================

def get_next_receiver_for_sender(sender):
    """
    Selects the next receiver from a GLOBAL shared queue.
    This ensures Sender 1 picks Person A, Sender 2 picks Person B, etc.
    Multiple rounds per day are allowed - will cycle through receivers repeatedly.
    """
    total = len(RECEIVERS)
    if total == 0:
        return None

    start_idx = state["global_receiver_index"] % total
    checked = 0
    
    # Loop through all receivers to find a valid one
    while checked < total:
        # Wrap around using modulo for continuous cycling
        idx = (start_idx + checked) % total
        receiver = RECEIVERS[idx]

        checked += 1

        # Validation Checks
        
        # Don't email yourself
        if receiver["email"].lower() == sender["email"].lower():
            continue

        # REMOVED: pair_sent_today check - this was blocking multiple rounds
        # if pair_sent_today(sender["email"], receiver["email"]):
        #     continue

        # Don't spam the receiver (max 8 hits per day from all senders)
        if receiver_hits_today(receiver["email"]) >= 8:
            continue

        # Found a valid receiver - update the global pointer for next time
        state["global_receiver_index"] = idx + 1
        save_state()
        return receiver

    # All receivers checked and none valid (all hit the 8/day limit or are yourself)
    return None
# ==========================================================
# SEND LOGIC
# ==========================================================

def maybe_send_email(sender, per_sender_limit):
    sender_email = sender["email"]
    domain = sender_domain(sender_email)

    if not can_send_today(sender_email, per_sender_limit):
        return False

    if not can_domain_send(domain, per_sender_limit):
        return False

    receiver = get_next_receiver_for_sender(sender)

    if not receiver:
        return False

    recent = get_recent_sent_to_receiver(sender_email, receiver["email"], limit=2)
    previous_email = recent[-1]["body"] if recent else ""

    email_type = "new email" if not previous_email else "follow-up email"

    # Call the updated function which now returns both
    subject, body = generate_email_ai(
        sender_name=sender["name"],
        receiver_name=receiver["name"],
        email_type=email_type,
        previous_email=previous_email
    )

    sent_ok = send_email(sender, receiver["email"], subject, body)
    return sent_ok

# ==========================================================
# STATUS
# ==========================================================

def print_status():
    return

# ==========================================================
# RUN NETWORK CYCLE (CHANGED: batch-of-4 + long break)
# ==========================================================

def run_network_cycle():
    day_num = get_warmup_day()
    per_sender_limit = get_daily_limit(day_num)

    # keep trying until no sender can send more right now
    while True:
        any_sent_this_round = False

        # keep sender order randomized per round
        senders_shuffled = SENDERS[:]
        random.shuffle(senders_shuffled)

        for sender in senders_shuffled:
            sender_email = sender["email"]

            if not can_send_today(sender_email, per_sender_limit):
                continue

            # If this sender already sent 4 in current batch, take long break first
            if get_batch_count(sender_email) >= LONG_BREAK_AFTER_EVERY:
                long_break = random.randint(MIN_LONG_BREAK, MAX_LONG_BREAK)
                print(f"[{now()}] Long break: {sender_email} | {long_break}s (~{round(long_break/60, 2)} min)")
                reset_batch_count(sender_email)
                save_state()
                time.sleep(long_break)

                # if business hours ended during break, stop cycle
                if not within_send_window():
                    return

            sent_ok = maybe_send_email(sender, per_sender_limit)

            if sent_ok:
                any_sent_this_round = True
                increment_batch_count(sender_email)
                save_state()

                # normal delay after each send
                delay = random.randint(MIN_SEND_DELAY, MAX_SEND_DELAY)
                print(f"[{now()}] Delay: {delay}s (~{round(delay/60, 2)} min)")
                time.sleep(delay)

                # if business hours ended during normal delay, stop cycle
                if not within_send_window():
                    return

        if not any_sent_this_round:
            break

# ==========================================================
# MAIN LOOP
# ==========================================================

if __name__ == "__main__":
    load_data()

    # ------------------------------------------------------
    # REPLY RECORD MODE
    # ------------------------------------------------------
    if len(sys.argv) >= 2:
        if sys.argv[1] == "--view":
            if len(sys.argv) < 3:
                sys.exit(1)
            view_convo(sys.argv[2])
            sys.exit(0)

        if "@" in sys.argv[1]:
            email = sys.argv[1]
            text = sys.argv[2] if len(sys.argv) > 2 else input("Enter their reply text:\n> ")
            record_response(email, text)
            sys.exit(0)

    # ------------------------------------------------------
    # NORMAL WARMUP MODE
    # ------------------------------------------------------
    acquire_lock()

    try:
        while True:
            try:
                if not within_send_window():
                    time.sleep(900)
                    continue

                print_status()
                run_network_cycle()
                save_state()
                save_message_log()

                sleep_time = random.randint(MIN_CYCLE_SLEEP, MAX_CYCLE_SLEEP)
                time.sleep(sleep_time)

            except KeyboardInterrupt:
                save_state()
                save_message_log()
                break

            except Exception:
                save_state()
                save_message_log()
                time.sleep(300)

    finally:
        release_lock()