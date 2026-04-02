import csv
import os
import logging
from datetime import datetime
from backend.config import ACCOUNTS_FILE, STATE_FILE, BOOK_CSV, START_DAILY_LIMIT, END_DAILY_LIMIT
from backend.utils.helpers import load_json, save_json

logger = logging.getLogger(__name__)

class AccountService:
    @staticmethod
    def get_accounts():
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
            sent_today = daily_counts.get(email.lower(), {}).get(today_str, 0)
            
            # Match master script limit calculation
            # Day 1 = 4, Day 2 = 5, ... up to 40
            limit = START_DAILY_LIMIT + (max(1, day) - 1)
            if limit > END_DAILY_LIMIT:
                limit = END_DAILY_LIMIT
            
            processed_accounts.append({
                "email": email,
                "name": acc.get("name"),
                "company": acc.get("company"),
                "sent_today": sent_today,
                "limit_today": limit,
                "day": max(1, day)
            })
        
        return processed_accounts

    @staticmethod
    def update_account(email, new_name=None, new_company=None):
        if not email:
            return False, "Email is required"
        
        accounts_data = load_json(ACCOUNTS_FILE, [])
        found = False
        for acc in accounts_data:
            if acc.get("email").lower() == email.lower():
                acc["name"] = new_name or acc.get("name")
                acc["company"] = new_company or acc.get("company")
                found = True
                break
        
        if not found:
            return False, "Account not found"
        
        save_json(ACCOUNTS_FILE, accounts_data)
        return True, "Account updated successfully"

    @staticmethod
    def add_account(email, password, name=None, company=None):
        if not email or not password:
            return False, "Email and password are required"
        
        accounts_data = load_json(ACCOUNTS_FILE, [])
        if any(acc.get("email").lower() == email.lower() for acc in accounts_data):
            return False, f"Account {email} already exists"
        
        new_account = {
            "email": email,
            "password": password,
            "name": name or email.split("@")[0],
            "company": company or ""
        }
        accounts_data.append(new_account)
        save_json(ACCOUNTS_FILE, accounts_data)
        return True, f"Account {email} added successfully"

    @staticmethod
    def get_receivers():
        receivers = []
        if os.path.exists(BOOK_CSV):
            try:
                with open(BOOK_CSV, "r", encoding="utf-8-sig") as f:
                    reader = csv.DictReader(f)
                    if reader.fieldnames:
                        normalized_map = {name.strip().lower(): name for name in reader.fieldnames}
                        email_key = normalized_map.get("email", "Email")
                        name_key = normalized_map.get("name", "Name")
                        
                        for row in reader:
                            receivers.append({
                                "email": row.get(email_key, "").strip(),
                                "name": row.get(name_key, "").strip()
                            })
            except Exception as e:
                logger.error(f"Error reading book.csv: {e}")
        return receivers

    @staticmethod
    def add_receiver(email, name=None):
        if not email or "@" not in email:
            return False, "Invalid email"
        
        try:
            receivers = AccountService.get_receivers()
            if any(r["email"].lower() == email.lower() for r in receivers):
                return False, "Receiver already exists"

            file_exists = os.path.exists(BOOK_CSV)
            with open(BOOK_CSV, "a", encoding="utf-8", newline="") as f:
                writer = csv.DictWriter(f, fieldnames=["Email", "Name"])
                if not file_exists:
                    writer.writeheader()
                writer.writerow({"Email": email, "Name": name or email.split("@")[0]})
            
            return True, f"Receiver {email} added successfully"
        except Exception as e:
            return False, str(e)

    @staticmethod
    def delete_receiver(email):
        if not email:
            return False, "Email is required"
            
        try:
            email = email.lower()
            receivers = []
            found = False
            if os.path.exists(BOOK_CSV):
                with open(BOOK_CSV, "r", encoding="utf-8-sig") as f:
                    reader = csv.DictReader(f)
                    if not reader.fieldnames:
                        return False, "Book is empty"
                        
                    email_key = next((k for k in reader.fieldnames if k.lower() == 'email'), 'Email')
                    name_key = next((k for k in reader.fieldnames if k.lower() == 'name'), 'Name')
                    
                    for row in reader:
                        row_email = (row.get(email_key) or "").strip().lower()
                        if row_email == email:
                            found = True
                            continue
                        receivers.append({name_key: row.get(name_key, ""), email_key: row.get(email_key, "")})
            
            if not found:
                return False, f"Receiver {email} not found"
                
            with open(BOOK_CSV, "w", encoding="utf-8", newline="") as f:
                writer = csv.DictWriter(f, fieldnames=[name_key, email_key])
                writer.writeheader()
                writer.writerows(receivers)
                
            return True, "Receiver deleted successfully"
        except Exception as e:
            return False, str(e)
