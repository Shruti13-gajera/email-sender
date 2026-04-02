import os
import threading
import time
import logging
from datetime import datetime
from backend.config import (STATE_FILE, MESSAGE_LOG_FILE, CONFIG_FILE, 
                            SEND_START_HOUR, SEND_END_HOUR)
from backend.utils.helpers import load_json, save_json
from backend.services.engine_service import WarmupEngine

logger = logging.getLogger(__name__)

# Global Engine Instance
engine = WarmupEngine()

class WarmupService:
    @staticmethod
    def start_warmup():
        if engine.start():
            return True, "Engine started"
        return False, "Engine already running"

    @staticmethod
    def stop_process():
        if engine.stop():
            return True, "Engine stopped"
        return False, "Failed to stop engine"

    @staticmethod
    def get_status():
        running = engine.thread is not None and engine.thread.is_alive()
        config = load_json(CONFIG_FILE, {"auto_recovery": False})
        
        return {
            "status": "running" if running else "idle",
            "auto_recovery": config.get("auto_recovery"),
            "timestamp": datetime.now().isoformat()
        }

    @staticmethod
    def get_stats():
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
        
        if checked_messages > 0:
            success_rate = round((inbox_messages / checked_messages) * 100)
        else:
            success_rate = 100 if total_messages > 0 else 0
        
        state["success_rate"] = f"{success_rate}%"
        state["total_messages"] = total_messages
        
        return state

    @staticmethod
    def watchdog_loop():
        logger.info("Watchdog thread started.")
        while True:
            try:
                config = load_json(CONFIG_FILE, {"auto_recovery": False})
                if config.get("auto_recovery"):
                    now = datetime.now()
                    is_business_hours = SEND_START_HOUR <= now.hour < SEND_END_HOUR
                    
                    if is_business_hours:
                        running = engine.thread is not None and engine.thread.is_alive()
                        if not running:
                            logger.info("Watchdog: Engine not running during business hours. Restarting...")
                            WarmupService.start_warmup()
                
                time.sleep(30)
            except Exception as e:
                logger.error(f"Watchdog error: {e}")
                time.sleep(10)

    def start_watchdog(self):
        thread = threading.Thread(target=self.watchdog_loop, daemon=True)
        thread.start()
