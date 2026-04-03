import smtplib
import random
import time
import os
import csv
import logging
import threading
import uuid
import urllib.parse
import re
from datetime import datetime
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from email.utils import make_msgid
from groq import Groq
from imap_utils import check_email_placement
from backend.config import (
    ACCOUNTS_FILE,
    STATE_FILE,
    MESSAGE_LOG_FILE,
    BOOK_CSV,
    SMTP_SERVER,
    SMTP_PORT,
    START_DAILY_LIMIT,
    END_DAILY_LIMIT,
    MIN_CYCLE_SLEEP,
    MAX_CYCLE_SLEEP,
    MIN_SEND_DELAY,
    MAX_SEND_DELAY,
    LONG_BREAK_AFTER_EVERY,
    MIN_LONG_BREAK,
    MAX_LONG_BREAK,
    SEND_START_HOUR,
    SEND_END_HOUR,
    GROQ_API_KEY,
    AI_MODEL,
    SPAM_WORDS,
    EMAIL_PROMPT,
    BASE_DIR,
    TRACKING_BASE_URL,
)
from backend.utils.helpers import load_json, save_json

logger = logging.getLogger(__name__)

class WarmupEngine:
    def __init__(self):
        self.stop_event = threading.Event()
        self._groq_client: Groq | None = None
        self.senders = []
        self.receivers = []
        self.state = {}
        self.message_log = {}
        self.thread = None

    def _get_groq(self) -> Groq:
        if self._groq_client is None:
            key = GROQ_API_KEY or os.getenv("GROQ_API_KEY")
            if not key:
                raise RuntimeError(
                    "GROQ_API_KEY is missing. Add it to a file named .env in your project root "
                    f"(this folder: {BASE_DIR}) — the same folder as run.py — with:\n"
                    "  GROQ_API_KEY=your_key_here\n"
                    "Do not put .env inside venv/Scripts/; the app does not load it from there."
                )
            self._groq_client = Groq(api_key=key)
        return self._groq_client

    def load_data(self):
        # Load Senders from accounts.json
        if not os.path.exists(ACCOUNTS_FILE):
            logger.error(f"❌ {ACCOUNTS_FILE} not found")
            return False
        self.senders = load_json(ACCOUNTS_FILE, [])
        for sender in self.senders:
            if "name" not in sender or not str(sender["name"]).strip():
                sender["name"] = sender["email"].split("@")[0]

        # Load Receivers from book.csv
        self.receivers = []
        if os.path.exists(BOOK_CSV):
            with open(BOOK_CSV, "r", encoding="utf-8-sig") as f:
                reader = csv.DictReader(f)
                if reader.fieldnames:
                    normalized_map = {name.strip().lower(): name for name in reader.fieldnames}
                    if "email" in normalized_map and "name" in normalized_map:
                        email_col = normalized_map["email"]
                        name_col = normalized_map["name"]
                        seen = set()
                        for row in reader:
                            email_val = (row.get(email_col) or "").strip()
                            name_val = (row.get(name_col) or "").strip()
                            if email_val and email_val.lower() not in seen:
                                seen.add(email_val.lower())
                                self.receivers.append({
                                    "email": email_val,
                                    "name": name_val if name_val else email_val.split("@")[0]
                                })
        
        # Load State & Logs
        self.state = load_json(STATE_FILE, {})
        self.message_log = load_json(MESSAGE_LOG_FILE, {})

        # Init state fields strictly as per master script
        if "warmup_start_date" not in self.state:
            self.state["warmup_start_date"] = datetime.now().strftime("%Y-%m-%d")
        for field in ["daily_counts", "sent_pairs_today", "receiver_history", 
                      "domain_daily_counts", "global_receiver_index", "batch_counts"]:
            if field not in self.state:
                self.state[field] = {} if field != "global_receiver_index" else 0

        return True

    def save_all(self):
        save_json(STATE_FILE, self.state)
        save_json(MESSAGE_LOG_FILE, self.message_log)

    # --- Helpers ---
    def get_warmup_day(self):
        start_date = datetime.strptime(self.state["warmup_start_date"], "%Y-%m-%d").date()
        day_num = (datetime.now().date() - start_date).days + 1
        return max(1, day_num)

    def get_daily_limit(self, day_num):
        limit = START_DAILY_LIMIT + (day_num - 1)
        return min(limit, END_DAILY_LIMIT)

    def within_send_window(self):
        hour = datetime.now().hour
        return SEND_START_HOUR <= hour < SEND_END_HOUR

    def sender_domain(self, email):
        return email.split("@")[-1].lower()

    # --- Tracking ---
    def ensure_tracking(self, email, domain):
        today = datetime.now().strftime("%Y-%m-%d")
        email = email.lower()
        domain = domain.lower()
        if email not in self.state["daily_counts"]: self.state["daily_counts"][email] = {}
        if today not in self.state["daily_counts"][email]: self.state["daily_counts"][email][today] = 0
        if domain not in self.state["domain_daily_counts"]: self.state["domain_daily_counts"][domain] = {}
        if today not in self.state["domain_daily_counts"][domain]: self.state["domain_daily_counts"][domain][today] = 0
        if email not in self.state["batch_counts"]: self.state["batch_counts"][email] = {}
        if today not in self.state["batch_counts"][email]: self.state["batch_counts"][email][today] = 0

    def get_sent_today(self, email):
        today = datetime.now().strftime("%Y-%m-%d")
        return self.state["daily_counts"].get(email.lower(), {}).get(today, 0)

    def get_domain_sent_today(self, domain):
        today = datetime.now().strftime("%Y-%m-%d")
        return self.state["domain_daily_counts"].get(domain.lower(), {}).get(today, 0)

    def get_domain_limit(self, per_sender_limit, domain):
        same_domain_senders = [s for s in self.senders if self.sender_domain(s["email"]) == domain.lower()]
        count = max(1, len(same_domain_senders))
        base = per_sender_limit * count
        day_num = self.get_warmup_day()
        if day_num <= 10:
            return max(count * START_DAILY_LIMIT, round(base * 0.85))
        return base

    # --- Receiver Selection (Round Robin) ---
    def get_next_receiver_for_sender(self, sender):
        total = len(self.receivers)
        if total == 0: return None
        
        start_idx = self.state.get("global_receiver_index", 0) % total
        for checked in range(total):
            idx = (start_idx + checked) % total
            receiver = self.receivers[idx]
            if receiver["email"].lower() == sender["email"].lower(): continue
            
            # Check receiver hits (max 8/day)
            hits = sum(1 for x in self.state["receiver_history"].get(receiver["email"].lower(), []) 
                       if x["date"] == datetime.now().strftime("%Y-%m-%d"))
            if hits >= 8: continue
            
            self.state["global_receiver_index"] = idx + 1
            return receiver
        return None

    # --- AI Generation ---
    def generate_email_ai(self, sender_name, receiver_name, email_type="new email", previous_email=""):
        prompt = EMAIL_PROMPT.format(
            sender_name=sender_name,
            receiver_name=receiver_name,
            email_type=email_type,
            previous_email=previous_email if previous_email else "None"
        )
        
        for attempt in range(3):
            try:
                response = self._get_groq().chat.completions.create(
                    model=AI_MODEL,
                    messages=[{"role": "user", "content": prompt}],
                    temperature=0.85
                )
                text = response.choices[0].message.content.strip()
                # Spam Score check
                if sum(word in text.lower() for word in SPAM_WORDS) > 0:
                    logger.warning(f"AI response contains spam words. Attempt {attempt+1}/3")
                    continue
                
                if "Subject:" in text:
                    parts = text.split("Subject:", 1)
                    body_sub = parts[1].strip()
                    first_nl = body_sub.find("\n")
                    if first_nl != -1:
                        return body_sub[:first_nl].strip(), body_sub[first_nl+1:].strip()
                return "Quick question", text
            except Exception as e:
                if "401" in str(e):
                    logger.error(f"❌ Groq API Unauthorized (401). Please check your API key in .env")
                else:
                    logger.error(f"❌ AI Generation Error: {e}")
                continue
        return "Checking in", "Just wanted to see how you are doing."

    # --- Sending ---
    def send_email(self, sender, receiver_email, subject, body):
        logger.info(f"{sender['email']} -> {receiver_email}")
        
        try:
            tracking_id = str(uuid.uuid4())
            
            # ✅ 1. Build plain-text version (always included for spam safety)
            plain_body = body

            # ✅ 3. Click Tracking — wrap any URLs found in the body
            def replace_link(match):
                url = match.group(0)
                encoded_url = urllib.parse.quote(url, safe="")
                return f"{TRACKING_BASE_URL}/track/click?tid={tracking_id}&url={encoded_url}"

            link_regex = r'https?://[^\s<>"]+|www\.[^\s<>"]+'

            # ✅ 2. Build Gmail-compatible HTML email body
            # Convert plain text to HTML paragraphs
            html_paragraphs = "".join(
                f"<p style='margin:0 0 12px 0;'>{line.strip()}</p>"
                for line in body.split("\n") if line.strip()
            )

            # Build tracked reply URL — logs as 'Opened'
            reply_link_url = f"{TRACKING_BASE_URL}/track/open?tid={tracking_id}&url={urllib.parse.quote('mailto:' + sender['email'], safe='')}"

            # ✅ 2. Tracking pixel — best-effort (Gmail may block, that's ok)
            pixel_url = f"{TRACKING_BASE_URL}/track/pixel.png?tid={tracking_id}"

            html_content = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
</head>
<body style="margin:0;padding:0;background-color:#ffffff;font-family:Arial,sans-serif;">
  <table width="100%" cellpadding="0" cellspacing="0" border="0" style="background:#ffffff;">
    <tr>
      <td style="padding:24px 16px;">
        <div style="max-width:560px;margin:0 auto;font-size:15px;line-height:1.65;color:#1a1a1a;">
          {html_paragraphs}
          <p style="margin:20px 0 0 0;font-size:14px;color:#555555;">
            — {sender.get('name', sender['email'].split('@')[0])}
          </p>
          <p style="margin:16px 0 0 0;font-size:13px;">
            <a href="{reply_link_url}" style="color:#1a73e8;text-decoration:none;">Reply</a>
          </p>
          <img src="{pixel_url}" width="1" height="1" style="display:none;border:0;outline:none;" alt="">
        </div>
      </td>
    </tr>
  </table>
</body>
</html>"""

            # Apply click tracking to any URLs inside the HTML
            html_content = re.sub(link_regex, replace_link, html_content)

            # ✅ Construct Multipart Message (plain first, html preferred by client)
            msg = MIMEMultipart("alternative")
            msg["Subject"] = subject
            msg["From"] = sender["email"]
            msg["To"] = receiver_email
            msg["Reply-To"] = sender["email"]
            msg["Date"] = datetime.now().strftime("%a, %d %b %Y %H:%M:%S %z")
            msg["Message-ID"] = make_msgid()

            msg.attach(MIMEText(plain_body, "plain", "utf-8"))
            msg.attach(MIMEText(html_content, "html", "utf-8"))

            with smtplib.SMTP(SMTP_SERVER, SMTP_PORT, timeout=30) as server:
                server.starttls()
                server.login(sender["email"], sender["password"])
                server.send_message(msg)
            
            # Update Tracking
            email = sender["email"].lower()
            domain = self.sender_domain(email)
            today = datetime.now().strftime("%Y-%m-%d")
            self.ensure_tracking(email, domain)
            
            self.state["daily_counts"][email][today] += 1
            self.state["domain_daily_counts"][domain][today] += 1
            if email not in self.state["batch_counts"]: self.state["batch_counts"][email] = {}
            self.state["batch_counts"][email][today] = self.state["batch_counts"][email].get(today, 0) + 1
            
            # Receiver history
            rec_email = receiver_email.lower()
            if rec_email not in self.state["receiver_history"]: self.state["receiver_history"][rec_email] = []
            self.state["receiver_history"][rec_email].append({"date": today, "sender": email, "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S")})
            self.state["receiver_history"][rec_email] = self.state["receiver_history"][rec_email][-200:]

            # Placement Check (only for internal accounts)
            time.sleep(7)
            placement = "NOT_FOUND"
            status = "Sent"
            rec_acc = next((s for s in self.senders if s["email"].lower() == rec_email), None)
            if rec_acc:
                placement = check_email_placement(rec_email, rec_acc["password"], msg["Message-ID"])
            
            if placement in ["INBOX", "SPAM"]:
                status = "Delivered"

            # Log Message
            if email not in self.message_log: self.message_log[email] = []
            self.message_log[email].append({
                "receiver": receiver_email,
                "subject": subject,
                "body": body,
                "message_id": msg["Message-ID"],
                "tracking_id": tracking_id,
                "placement": placement,
                "status": status,
                "sent_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "opened_at": None,
                "clicked_at": None
            })
            self.save_all()
            return True
        except Exception as e:
            logger.error(f"❌ Error sending from {sender['email']}: {e}")
            return False

    def maybe_send_email(self, sender, limit):
        email = sender["email"].lower()
        domain = self.sender_domain(email)
        
        if self.get_sent_today(email) >= limit: return False
        if self.get_domain_sent_today(domain) >= self.get_domain_limit(limit, domain): return False
        
        receiver = self.get_next_receiver_for_sender(sender)
        if not receiver: return False
        
        # Get recent context for follow-up
        recent = [m for m in self.message_log.get(email, []) if m["receiver"].lower() == receiver["email"].lower()]
        prev_body = recent[-1]["body"] if recent else ""
        
        subject, body = self.generate_email_ai(
            sender_name=sender["name"],
            receiver_name=receiver["name"],
            email_type="new email" if not prev_body else "follow-up email",
            previous_email=prev_body
        )
        
        return self.send_email(sender, receiver["email"], subject, body)

    # --- Main Loop ---
    def run(self):
        logger.debug("Engine thread starting...")
        if not self.load_data(): return
        
        while not self.stop_event.is_set():
            try:
                if not self.within_send_window():
                    self.stop_event.wait(900)
                    continue
                
                day_num = self.get_warmup_day()
                limit = self.get_daily_limit(day_num)
                
                any_sent_this_round = False
                shuffled_senders = self.senders[:]
                random.shuffle(shuffled_senders)
                
                today = datetime.now().strftime("%Y-%m-%d")
                
                for sender in shuffled_senders:
                    if self.stop_event.is_set(): break
                    email = sender["email"].lower()
                    
                    # Batch Break Check
                    batch_today = self.state.get("batch_counts", {}).get(email, {}).get(today, 0)
                    if batch_today >= LONG_BREAK_AFTER_EVERY:
                        wait = random.randint(MIN_LONG_BREAK, MAX_LONG_BREAK)
                        logger.debug(f"Long break for {email}: {round(wait/60, 1)}min")
                        # Reset batch count for this sender by just continuing without resetting 
                        # actually the master script resets it here:
                        if email in self.state["batch_counts"]:
                           self.state["batch_counts"][email][today] = 0
                        self.save_all()
                        self.stop_event.wait(wait)
                        if self.stop_event.is_set(): break

                    if self.maybe_send_email(sender, limit):
                        any_sent_this_round = True
                        self.save_all()
                        delay = random.randint(MIN_SEND_DELAY, MAX_SEND_DELAY)
                        logger.info(f"Send delay: {delay}s")
                        self.stop_event.wait(delay)
                        if self.stop_event.is_set(): break
                        if not self.within_send_window(): break

                if not any_sent_this_round:
                    wait = random.randint(MIN_CYCLE_SLEEP, MAX_CYCLE_SLEEP)
                    logger.info(f"Nothing to send. Sleeping for {wait}s...")
                    self.stop_event.wait(wait)

            except Exception as e:
                logger.error(f"Engine loop error: {e}")
                self.stop_event.wait(300)

    def start(self):
        if self.thread and self.thread.is_alive(): return False
        self.stop_event.clear()
        self.thread = threading.Thread(target=self.run, daemon=True)
        self.thread.start()
        return True

    def stop(self):
        self.stop_event.set()
        if self.thread:
            self.thread.join(timeout=5)
        return True
