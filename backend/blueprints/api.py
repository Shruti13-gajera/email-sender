from flask import Blueprint, jsonify, request, redirect, make_response
from datetime import datetime
from backend.services.warmup_service import WarmupService
from backend.services.account_service import AccountService
from backend.services.email_service import EmailService
from backend.utils.helpers import load_json, save_json
from backend.config import CONFIG_FILE, MESSAGE_LOG_FILE
import logging

logger = logging.getLogger(__name__)
api_bp = Blueprint("api", __name__)

@api_bp.route("/status")
def status():
    return jsonify(WarmupService.get_status())

@api_bp.route("/settings", methods=["POST"])
def update_settings():
    data = request.json
    config = load_json(CONFIG_FILE, {"auto_recovery": False})
    
    if "auto_recovery" in data:
        config["auto_recovery"] = bool(data["auto_recovery"])
        save_json(CONFIG_FILE, config)
        logger.info(f"Auto-recovery set to: {config['auto_recovery']}")
    
    return jsonify(config)

@api_bp.route("/stats")
def stats():
    return jsonify(WarmupService.get_stats())

@api_bp.route("/test-connection", methods=["POST"])
def test_connection():
    data = request.json
    email = data.get("email")
    
    if not email:
        return jsonify({"message": "Email is required", "success": False}), 400
    
    success, message = EmailService.test_connection(email)
    return jsonify({"message": message, "success": success}), 200 if success else 401

@api_bp.route("/accounts/update", methods=["POST"])
def update_account():
    data = request.json
    email = data.get("email")
    new_name = data.get("name")
    new_company = data.get("company")
    
    success, message = AccountService.update_account(email, new_name, new_company)
    return jsonify({"message": message, "success": success}), 200 if success else 400

@api_bp.route("/accounts")
def accounts():
    return jsonify(AccountService.get_accounts())

@api_bp.route("/accounts", methods=["POST"])
def add_account():
    data = request.json
    email = data.get("email")
    password = data.get("password")
    name = data.get("name")
    company = data.get("company")
    
    success, message = AccountService.add_account(email, password, name, company)
    return jsonify({"message": message, "success": success}), 201 if success else 400

@api_bp.route("/logs")
def logs():
    logs_data = load_json(MESSAGE_LOG_FILE, [])
    if isinstance(logs_data, dict):
        all_logs = []
        for sender, messages in logs_data.items():
            for msg in messages:
                placement = msg.get("placement", "NOT_FOUND")
                status = msg.get("status", "Sent")
                status_tag = f" [{status}]"
                placement_tag = f" ({placement})" if placement != "NOT_FOUND" else ""
                
                all_logs.append({
                    "time": msg.get("sent_at", "Unknown"),
                    "msg": f"[{sender}] -> {msg.get('receiver')}: {msg.get('subject')}{status_tag}{placement_tag}"
                })
        all_logs.sort(key=lambda x: x["time"], reverse=True)
        return jsonify(all_logs[:50])
    return jsonify(logs_data[-50:])

@api_bp.route("/track/pixel.png")
def track_pixel():
    tid = request.args.get("tid")
    if tid:
        update_log_status(tid, "Opened", "opened_at")
    
    # Return 1x1 transparent PNG
    pixel_data = (
        b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
        b"\x08\x06\x00\x00\x00\x1f\x15\xc4\x89\x00\x00\x00\nIDATx\x9cc\x00\x01"
        b"\x00\x00\x05\x00\x01\r\n\x2e\x2e\x00\x00\x00\x00IEND\xaeB`\x82"
    )
    response = make_response(pixel_data)
    response.headers.set("Content-Type", "image/png")
    response.headers.set("Cache-Control", "no-cache, no-store, must-revalidate")
    return response

@api_bp.route("/track/click")
def track_click():
    tid = request.args.get("tid")
    url = request.args.get("url")
    if tid:
        update_log_status(tid, "Clicked", "clicked_at")
    
    if url:
        return redirect(url)
    return "Link tracking active", 200

@api_bp.route("/track/open")
def track_open():
    tid = request.args.get("tid")
    url = request.args.get("url")
    if tid:
        update_log_status(tid, "Opened", "opened_at")
    
    if url:
        return redirect(url)
    return "Open tracking active", 200

def update_log_status(tid, new_status, timestamp_field):
    logs = load_json(MESSAGE_LOG_FILE, {})
    if not isinstance(logs, dict): return
    
    modified = False
    for sender in logs:
        for msg in logs[sender]:
            if msg.get("tracking_id") == tid:
                # Don't downgrade status (e.g. if already Clicked, don't set to Opened)
                current_status = msg.get("status", "Sent")
                status_priority = {"Sent": 1, "Delivered": 2, "Opened": 3, "Clicked": 4}
                if status_priority.get(new_status, 0) > status_priority.get(current_status, 0):
                    msg["status"] = new_status
                
                msg[timestamp_field] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                modified = True
                break
        if modified: break
    
    if modified:
        save_json(MESSAGE_LOG_FILE, logs)

@api_bp.route("/receivers", methods=["GET"])
def get_receivers():
    return jsonify(AccountService.get_receivers())

@api_bp.route("/receivers", methods=["POST"])
def add_receiver():
    data = request.json
    email = data.get("email", "").strip()
    name = data.get("name", "").strip()
    
    success, message = AccountService.add_receiver(email, name)
    return jsonify({"message": message, "success": success}), 200 if success else 400

@api_bp.route("/receivers", methods=["DELETE"])
def delete_receiver():
    data = request.json
    email = data.get("email", "").strip()
    
    success, message = AccountService.delete_receiver(email)
    return jsonify({"message": message, "success": success}), 200 if success else 400

@api_bp.route("/start", methods=["POST"])
def api_start():
    success, result = WarmupService.start_warmup()
    if success:
        return jsonify({"message": "Process started", "pid": result, "success": True})
    else:
        return jsonify({"message": result, "success": False}), 400

@api_bp.route("/stop", methods=["POST"])
def stop_process():
    success, message = WarmupService.stop_process()
    return jsonify({"message": message, "success": success}), 200 if success else 400

@api_bp.route("/record-reply", methods=["POST"])
def record_reply():
    data = request.json
    email = data.get("email")
    text = data.get("text")
    
    if not email or not text:
        return jsonify({"message": "Email and text are required", "success": False}), 400
        
    success, message = EmailService.record_reply(email, text)
    return jsonify({"message": message, "success": success}), 200 if success else 500

@api_bp.route("/send-email", methods=["POST"])
def send_email_api():
    data = request.json
    sender_email = data.get("sender")
    receiver_email = data.get("receiver")
    subject = data.get("subject")
    body = data.get("body")

    if not all([sender_email, receiver_email, subject, body]):
        return jsonify({"message": "Missing required fields (sender, receiver, subject, body)", "success": False}), 400

    success, message = EmailService.send_email_api(sender_email, receiver_email, subject, body)
    return jsonify({"message": message, "success": success}), 200 if success else 500
