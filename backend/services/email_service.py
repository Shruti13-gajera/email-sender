import smtplib
import time
import logging
import os
import re
import json
import uuid
import urllib.parse
from datetime import datetime
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from email.utils import make_msgid
from backend.config import SMTP_SERVER, SMTP_PORT, ACCOUNTS_FILE, STATE_FILE, MESSAGE_LOG_FILE, DATA_DIR, TRACKING_BASE_URL
from backend.utils.helpers import load_json, save_json
from imap_utils import check_email_placement

logger = logging.getLogger(__name__)

class EmailService:
    @staticmethod
    def get_smtp_session(sender_acc):
        try:
            server = smtplib.SMTP(SMTP_SERVER, SMTP_PORT, timeout=30)
            server.starttls()
            server.login(sender_acc["email"], sender_acc["password"])
            return server
        except Exception as e:
            logger.error(f"SMTP login failed for {sender_acc.get('email')}: {e}")
            return None

    @staticmethod
    def test_connection(email):
        accounts_data = load_json(ACCOUNTS_FILE, [])
        sender_acc = next((acc for acc in accounts_data if acc.get("email").lower() == email.lower()), None)
        
        if not sender_acc:
            return False, "Account not found"
        
        try:
            session = EmailService.get_smtp_session(sender_acc)
            if session:
                session.quit()
                return True, "Connection successful"
            else:
                return False, "Authentication failed"
        except Exception as e:
            return False, str(e)

    @staticmethod
    def send_email_api(sender_email, receiver_email, subject, body):
        accounts_data = load_json(ACCOUNTS_FILE, [])
        sender_acc = next((acc for acc in accounts_data if acc.get("email").lower() == sender_email.lower()), None)

        if not sender_acc:
            return False, "Sender account not found"

        try:
            tracking_id = str(uuid.uuid4())
            
            # Prepare HTML Body with Click and Open Tracking
            html_body = body.replace("\n", "<br>")
            
            # Click Tracking: Replace links
            def replace_link(match):
                url = match.group(0)
                encoded_url = urllib.parse.quote(url)
                return f"{TRACKING_BASE_URL}/track/click?tid={tracking_id}&url={encoded_url}"

            link_regex = r'https?://[^\s<>"]+|www\.[^\s<>"]+'
            html_body = re.sub(link_regex, replace_link, html_body)
            
            # Open Tracking Pixel
            pixel_url = f"{TRACKING_BASE_URL}/track/pixel.png?tid={tracking_id}"
            html_body += f'<img src="{pixel_url}" width="1" height="1" style="display:none;" alt="">'
            
            # Construct Multipart Message
            msg = MIMEMultipart("alternative")
            msg["Subject"] = subject
            msg["From"] = sender_email
            msg["To"] = receiver_email
            msg["Reply-To"] = sender_email
            msg["Date"] = datetime.now().strftime("%a, %d %b %Y %H:%M:%S %z")
            msg["Message-ID"] = make_msgid()

            msg.attach(MIMEText(body, "plain", "utf-8"))
            msg.attach(MIMEText(f"<html><body>{html_body}</body></html>", "html", "utf-8"))

            session = EmailService.get_smtp_session(sender_acc)
            if not session:
                return False, "Failed to connect to SMTP server"

            with session:
                session.send_message(msg)

            # Update State
            state = load_json(STATE_FILE)
            today = datetime.now().strftime("%Y-%m-%d")
            email = sender_email.lower()
            
            if "daily_counts" not in state: state["daily_counts"] = {}
            if email not in state["daily_counts"]: state["daily_counts"][email] = {}
            state["daily_counts"][email][today] = state["daily_counts"][email].get(today, 0) + 1
            
            # Receiver history hit
            rec_email = receiver_email.lower()
            if "receiver_history" not in state: state["receiver_history"] = {}
            if rec_email not in state["receiver_history"]: state["receiver_history"][rec_email] = []
            state["receiver_history"][rec_email].append({"date": today, "sender": email, "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S")})
            state["receiver_history"][rec_email] = state["receiver_history"][rec_email][-200:]
            
            save_json(STATE_FILE, state)

            # Placement Detection
            time.sleep(7)
            placement = "NOT_FOUND"
            status = "Sent"
            receiver_acc = next((acc for acc in accounts_data if acc.get("email").lower() == rec_email), None)
            if receiver_acc:
                placement = check_email_placement(rec_email, receiver_acc["password"], msg["Message-ID"])
            
            if placement in ["INBOX", "SPAM"]:
                status = "Delivered"

            # Log Message
            logs_data = load_json(MESSAGE_LOG_FILE, {})
            if not isinstance(logs_data, dict): logs_data = {}
            if email not in logs_data: logs_data[email] = []
            logs_data[email].append({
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
            save_json(MESSAGE_LOG_FILE, logs_data)

            return True, f"Email sent successfully. Placement: {placement}" if placement != "NOT_FOUND" else "Email sent successfully."
        except Exception as e:
            return False, str(e)

    @staticmethod
    def record_reply(receiver_email, text):
        """Logic from master script for recording conversational context."""
        logs_dir = os.path.join(DATA_DIR, "logs")
        os.makedirs(logs_dir, exist_ok=True)
        
        safe_email = re.sub(r'[^\w@._-]', '_', receiver_email)
        path = os.path.join(logs_dir, f"convo_{safe_email}.json")
        
        convo = load_json(path, {"emails_sent": 0})
        convo["last_response"] = datetime.now().isoformat()
        convo["response_text"] = text.strip()
        
        save_json(path, convo)
        return True, "Reply recorded successfully"
