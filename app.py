import csv
import json
import logging
import os
import signal
import subprocess
import threading
import time
from datetime import datetime

from flask import Flask, jsonify, render_template, request
from flask_cors import CORS

from main import get_smtp_session
from imap_utils import check_email_placement

app = Flask(__name__)
CORS(app)

# ==========================================================
# CONFIG & PATHS
# ==========================================================
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
ACCOUNTS_FILE = os.path.join(BASE_DIR, "accounts.json")
STATE_FILE = os.path.join(BASE_DIR, "warmup_state.json")
MESSAGE_LOG_FILE = os.path.join(BASE_DIR, "message_log.json")
BOOK_CSV = os.path.join(BASE_DIR, "book.csv")
LOCK_FILE = os.path.join(BASE_DIR, "warmup.lock")
CONFIG_FILE = os.path.join(BASE_DIR, "config.json")
MAIN_SCRIPT = os.path.join(BASE_DIR, "main.py")
PYTHON_EXE = os.path.join(BASE_DIR, "venv", "Scripts", "python.exe")

# Business hours (matching main.py)
SEND_START_HOUR = 8
SEND_END_HOUR = 20

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# ==========================================================
# HELPERS
# ==========================================================

def load_json(path, default=None):
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception as e:
            logger.error(f"Error loading {path}: {e}")
    return default or {}

def save_json(path, data):
    try:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
    except Exception as e:
        logger.error(f"Error saving {path}: {e}")

def get_running_pid():
    if os.path.exists(LOCK_FILE):
        try:
            with open(LOCK_FILE, "r", encoding="utf-8") as f:
                return int(f.read().strip())
        except:
            return None
    return None

def is_process_running(pid):
    if pid is None:
        return False
    try:
        # Check if process is still alive (Windows)
        res = subprocess.run(["tasklist", "/FI", f"PID eq {pid}"], capture_output=True, text=True)
        return str(pid) in res.stdout
    except:
        return False

def start_warmup():
    pid = get_running_pid()
    if is_process_running(pid):
        return False, "Already running"
    
    try:
        proc = subprocess.Popen([PYTHON_EXE, MAIN_SCRIPT], 
                                cwd=BASE_DIR,
                                stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL,
                                start_new_session=True)
        return True, proc.pid
    except Exception as e:
        return False, str(e)

# ==========================================================
# WATCHDOG
# ==========================================================

def watchdog_loop():
    logger.info("Watchdog thread started.")
    while True:
        try:
            config = load_json(CONFIG_FILE, {"auto_recovery": False})
            if config.get("auto_recovery"):
                # Check business hours
                now = datetime.now()
                is_business_hours = SEND_START_HOUR <= now.hour < SEND_END_HOUR
                
                if is_business_hours:
                    pid = get_running_pid()
                    if not is_process_running(pid):
                        logger.info("Watchdog: Process not running during business hours. Restarting...")
                        # Cleanup stale lock if needed
                        if os.path.exists(LOCK_FILE):
                            try: os.remove(LOCK_FILE)
                            except: pass
                        
                        start_warmup()
            
            time.sleep(30)
        except Exception as e:
            logger.error(f"Watchdog error: {e}")
            time.sleep(10)

# Start watchdog in background
threading.Thread(target=watchdog_loop, daemon=True).start()

# ==========================================================
# API ENDPOINTS
# ==========================================================

@app.route("/")
def index():
    return render_template("index.html")

@app.route("/api/status")
def status():
    pid = get_running_pid()
    running = is_process_running(pid)
    if not running and os.path.exists(LOCK_FILE):
        try: os.remove(LOCK_FILE)
        except: pass
    
    config = load_json(CONFIG_FILE, {"auto_recovery": False})
    
    return jsonify({
        "status": "running" if running else "idle",
        "pid": pid,
        "auto_recovery": config.get("auto_recovery"),
        "timestamp": datetime.now().isoformat()
    })

@app.route("/api/settings", methods=["POST"])
def update_settings():
    data = request.json
    config = load_json(CONFIG_FILE, {"auto_recovery": False})
    
    if "auto_recovery" in data:
        config["auto_recovery"] = bool(data["auto_recovery"])
        save_json(CONFIG_FILE, config)
        logger.info(f"Auto-recovery set to: {config['auto_recovery']}")
    
    return jsonify(config)

@app.route("/api/stats")
@app.route("/analytics")
def stats():
    state = load_json(STATE_FILE)
    logs_data = load_json(MESSAGE_LOG_FILE, {})
    
    total_messages = 0
    inbox_messages = 0
    checked_messages = 0

    if isinstance(logs_data, dict):
        for sender in logs_data:
            messages = logs_data[sender]
            total_messages += len(messages)
            for m in messages:
                placement = m.get("placement")
                if placement:
                    checked_messages += 1
                    if placement == "INBOX":
                        inbox_messages += 1
    
    # Calculate success rate based on placement if available
    if checked_messages > 0:
        success_rate = round((inbox_messages / checked_messages) * 100)
    else:
        # Fallback to 100% if no placement has been checked yet but messages exist
        success_rate = 100 if total_messages > 0 else 0
    
    state["success_rate"] = f"{success_rate}%"
    state["total_messages"] = total_messages
    
    return jsonify(state)

@app.route("/api/test-connection", methods=["POST"])
def test_connection():
    data = request.json
    email = data.get("email")
    
    if not email:
        return jsonify({"message": "Email is required"}), 400
    
    accounts_data = load_json(ACCOUNTS_FILE, [])
    sender_acc = next((acc for acc in accounts_data if acc.get("email") == email), None)
    
    if not sender_acc:
        return jsonify({"message": "Account not found"}), 404
    
    # Try to establish SMTP session
    try:
        session = get_smtp_session(sender_acc)
        if session:
            session.quit()
            return jsonify({"message": "Connection successful", "success": True})
        else:
            return jsonify({"message": "Authentication failed", "success": False}), 401
    except Exception as e:
        return jsonify({"message": str(e), "success": False}), 500

@app.route("/api/accounts/update", methods=["POST"])
def update_account():
    data = request.json
    email = data.get("email")
    new_name = data.get("name")
    new_company = data.get("company")
    
    if not email:
        return jsonify({"message": "Email is required"}), 400
    
    accounts_data = load_json(ACCOUNTS_FILE, [])
    found = False
    for acc in accounts_data:
        if acc.get("email") == email:
            acc["name"] = new_name or acc.get("name")
            acc["company"] = new_company or acc.get("company")
            found = True
            break
    
    if not found:
        return jsonify({"message": "Account not found"}), 404
    
    save_json(ACCOUNTS_FILE, accounts_data)
    return jsonify({"message": "Account updated successfully", "success": True})

@app.route("/api/accounts")
def accounts():
    accounts_data = load_json(ACCOUNTS_FILE, [])
    state = load_json(STATE_FILE)
    
    start_date_str = state.get("warmup_start_date")
    day = 1
    if start_date_str:
        try:
            start_date = datetime.strptime(start_date_str, "%Y-%m-%d").date()
            day = (datetime.now().date() - start_date).days + 1
        except: pass
    
    daily_counts = state.get("daily_counts", {})
    today_str = datetime.now().strftime("%Y-%m-%d")
    
    processed_accounts = []
    for acc in accounts_data:
        email = acc.get("email")
        # Support both current format and legacy if needed
        sent_today = daily_counts.get(email, {}).get(today_str, 0)
        
        limit = 4
        if day > 1:
            limit = int(round(4 + (40 - 4) * (min(35, day) - 1) / (35 - 1)))
        
        processed_accounts.append({
            "email": email,
            "name": acc.get("name"),
            "company": acc.get("company"),
            "sent_today": sent_today,
            "limit_today": limit,
            "day": max(1, day)
        })
    
    return jsonify(processed_accounts)

@app.route("/api/logs")
@app.route("/emails")
def logs():
    logs_data = load_json(MESSAGE_LOG_FILE, [])
    if isinstance(logs_data, dict):
        # Merge logs from all senders and sort by time
        all_logs = []
        for sender, messages in logs_data.items():
            for msg in messages:
                placement = msg.get("placement", "NOT_FOUND")
                placement_tag = f" [{placement}]" if placement != "NOT_FOUND" else ""
                all_logs.append({
                    "time": msg.get("sent_at", "Unknown"),
                    "msg": f"[{sender}] -> {msg.get('receiver')}: {msg.get('subject')}{placement_tag}"
                })
        all_logs.sort(key=lambda x: x["time"], reverse=True)
        return jsonify(all_logs[:50])
    return jsonify(logs_data[-50:])

@app.route("/api/receivers", methods=["GET"])
def get_receivers():
    receivers = []
    if os.path.exists(BOOK_CSV):
        try:
            with open(BOOK_CSV, "r", encoding="utf-8") as f:
                reader = csv.DictReader(f)
                for row in reader:
                    receivers.append({
                        "email": row.get("Email", "").strip(),
                        "name": row.get("Name", "").strip()
                    })
        except Exception as e:
            logger.error(f"Error reading book.csv: {e}")
    return jsonify(receivers)

@app.route("/api/receivers", methods=["POST"])
def add_receiver():
    data = request.json
    email = data.get("email", "").strip()
    name = data.get("name", "").strip()
    
    if not email or "@" not in email:
        return jsonify({"message": "Invalid email"}), 400
    
    try:
        # Check if already exists
        exists = False
        if os.path.exists(BOOK_CSV):
            with open(BOOK_CSV, "r", encoding="utf-8") as f:
                reader = csv.DictReader(f)
                for row in reader:
                    if row.get("Email", "").strip().lower() == email.lower():
                        exists = True
                        break
        
        if exists:
            return jsonify({"message": "Receiver already exists"}), 400

        # Append to CSV
        file_exists = os.path.exists(BOOK_CSV)
        with open(BOOK_CSV, "a", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=["Email", "Name"])
            if not file_exists:
                writer.writeheader()
            writer.writerow({"Email": email, "Name": name or email.split("@")[0]})
        
        return jsonify({"message": f"Receiver {email} added successfully"})
    except Exception as e:
        logger.error(f"Error writing to book.csv: {e}")
        return jsonify({"error": str(e)}), 500

@app.route("/api/start", methods=["POST"])
@app.route("/start-warmup", methods=["POST"])
def api_start():
    success, result = start_warmup()
    if success:
        return jsonify({"message": "Process started", "pid": result})
    else:
        return jsonify({"message": result}), 400

@app.route("/api/stop", methods=["POST"])
@app.route("/stop-warmup", methods=["POST"])
def stop_process():
    pid = get_running_pid()
    if not is_process_running(pid):
        return jsonify({"message": "Process not running"}), 400
    
    try:
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)])
        if os.path.exists(LOCK_FILE):
            try: os.remove(LOCK_FILE)
            except: pass
        return jsonify({"message": "Process stopped"})
    except Exception as e:
        return jsonify({"error": str(e)}), 500

@app.route("/send-email", methods=["POST"])
def send_email_api():
    data = request.json
    sender_email = data.get("sender")
    receiver_email = data.get("receiver")
    subject = data.get("subject")
    body = data.get("body")

    if not all([sender_email, receiver_email, subject, body]):
        return jsonify({"message": "Missing required fields (sender, receiver, subject, body)"}), 400

    accounts_data = load_json(ACCOUNTS_FILE, [])
    sender_acc = next((acc for acc in accounts_data if acc.get("email") == sender_email), None)

    if not sender_acc:
        return jsonify({"message": "Sender account not found"}), 404

    try:
        from email.mime.text import MIMEText
        from email.utils import make_msgid
        
        msg = MIMEText(body, _charset="utf-8")
        msg["Subject"] = subject
        msg["From"] = sender_email
        msg["To"] = receiver_email
        msg["Reply-To"] = sender_email
        msg["Date"] = datetime.now().strftime("%a, %d %b %Y %H:%M:%S %z")
        msg["Message-ID"] = make_msgid()

        session = get_smtp_session(sender_acc)
        if not session:
            return jsonify({"message": "Failed to connect to SMTP server", "success": False}), 500

        with session:
            session.send_message(msg)

        # Log the success
        state = load_json(STATE_FILE)
        if "daily_counts" not in state: state["daily_counts"] = {}
        if sender_email.lower() not in state["daily_counts"]: state["daily_counts"][sender_email.lower()] = {}
        today = datetime.now().strftime("%Y-%m-%d")
        state["daily_counts"][sender_email.lower()][today] = state["daily_counts"][sender_email.lower()].get(today, 0) + 1
        save_json(STATE_FILE, state)

        # Placement Detection (New)
        time.sleep(7) # Wait for delivery
        placement = "NOT_FOUND"
        receiver_acc = next((acc for acc in accounts_data if acc.get("email").lower() == receiver_email.lower()), None)
        
        if receiver_acc:
            placement = check_email_placement(receiver_email, receiver_acc["password"], msg["Message-ID"])

        logs_data = load_json(MESSAGE_LOG_FILE, {})
        if not isinstance(logs_data, dict): logs_data = {}
        if sender_email.lower() not in logs_data: logs_data[sender_email.lower()] = []
        logs_data[sender_email.lower()].append({
            "receiver": receiver_email,
            "subject": subject,
            "body": body,
            "message_id": msg["Message-ID"],
            "placement": placement,
            "sent_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        })
        save_json(MESSAGE_LOG_FILE, logs_data)

        message = f"Email sent successfully. Placement: {placement}" if placement != "NOT_FOUND" else "Email sent successfully."
        return jsonify({"message": message, "success": True, "placement": placement})
    except Exception as e:
        logger.error(f"Error sending email: {e}")
        return jsonify({"message": str(e), "success": False}), 500

@app.route("/api/receivers", methods=["DELETE"])
def delete_receiver():
    try:
        data = request.json
        if not data:
            return jsonify({"message": "No data provided"}), 400
            
        email = data.get("email", "").strip().lower()
        if not email:
            return jsonify({"message": "Email is required"}), 400
        
        receivers = []
        found = False
        if os.path.exists(BOOK_CSV):
            with open(BOOK_CSV, "r", encoding="utf-8-sig", newline="") as f:
                # Handle potential blank lines and header case sensitivity
                reader = csv.DictReader(f)
                if not reader.fieldnames:
                    return jsonify({"message": "Book is empty"}), 404
                    
                # Find the actual key name for email (case insensitive)
                email_key = next((k for k in reader.fieldnames if k.lower() == 'email'), 'Email')
                name_key = next((k for k in reader.fieldnames if k.lower() == 'name'), 'Name')
                
                for row in reader:
                    row_email = (row.get(email_key) or "").strip().lower()
                    if row_email == email:
                        found = True
                        continue
                    receivers.append({name_key: row.get(name_key, ""), email_key: row.get(email_key, "")})
        
        if not found:
            logger.warning(f"Delete failed: Receiver {email} not found in {BOOK_CSV}")
            return jsonify({"message": f"Receiver {email} not found"}), 404
            
        with open(BOOK_CSV, "w", encoding="utf-8", newline="") as f:
            # Preserve original headers
            writer = csv.DictWriter(f, fieldnames=[name_key, email_key])
            writer.writeheader()
            writer.writerows(receivers)
            
        logger.info(f"Successfully deleted receiver: {email}")
        return jsonify({"message": "Receiver deleted successfully", "success": True})
    except Exception as e:
        logger.error(f"Error in delete_receiver: {e}")
        return jsonify({"message": str(e), "success": False}), 500

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000)
