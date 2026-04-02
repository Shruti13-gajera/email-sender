import imaplib
import email
import time
import logging

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

def get_imap_server(email_addr):
    """Derive IMAP server from email domain."""
    domain = email_addr.split('@')[-1].lower()
    if "gmail.com" in domain:
        return "imap.gmail.com"
    if "outlook.com" in domain or "hotmail.com" in domain:
        return "outlook.office365.com"
    if "advaitlab.cloud" in domain or "rebbitai.com" in domain:
        # Assuming these are hosted on Hostinger based on main.py SMTP server
        return "imap.hostinger.com"
    # Default fallback
    return f"imap.{domain}"

def check_email_placement(email_addr, password, message_id, timeout=30):
    """
    Search for a message by Message-ID in Inbox and Spam folders.
    Returns: 'INBOX', 'SPAM', or 'NOT_FOUND'
    """
    imap_server = get_imap_server(email_addr)
    mail = None
    try:
        mail = imaplib.IMAP4_SSL(imap_server, timeout=timeout)
        mail.login(email_addr, password)
        
        # 1. Check INBOX
        mail.select("INBOX")
        status, data = mail.search(None, f'(HEADER Message-ID "{message_id}")')
        if status == 'OK' and data[0]:
            return "INBOX"

        # 2. Check Common Spam Folders
        # Folder names vary by provider
        spam_folders = ["Spam", "Junk", "Junk Email", "[Gmail]/Spam", "INBOX.Spam"]
        
        # Try to find which spam folder exists
        status, folder_list = mail.list()
        existing_folders = []
        if status == 'OK':
            for f in folder_list:
                # Format: (FLAGS) "DELIMITER" "NAME"
                folder_name = f.decode().split('"')[-2]
                existing_folders.append(folder_name)

        for folder in spam_folders:
            # Check if folder exists in mail.list() or just try selecting it
            if any(folder.lower() == ef.lower() for ef in existing_folders):
                try:
                    mail.select(f'"{folder}"')
                    status, data = mail.search(None, f'(HEADER Message-ID "{message_id}")')
                    if status == 'OK' and data[0]:
                        return "SPAM"
                except:
                    continue

        return "NOT_FOUND"

    except Exception as e:
        logger.error(f"IMAP check failed for {email_addr}: {e}")
        return "NOT_FOUND"
    finally:
        if mail:
            try:
                mail.logout()
            except:
                pass
