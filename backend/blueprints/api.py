from flask import Blueprint, jsonify, request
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
                placement_tag = f" [{placement}]" if placement != "NOT_FOUND" else ""
                all_logs.append({
                    "time": msg.get("sent_at", "Unknown"),
                    "msg": f"[{sender}] -> {msg.get('receiver')}: {msg.get('subject')}{placement_tag}"
                })
        all_logs.sort(key=lambda x: x["time"], reverse=True)
        return jsonify(all_logs[:50])
    return jsonify(logs_data[-50:])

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
