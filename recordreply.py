"""
record_reply.py
───────────────
Run this whenever a recipient replies to your email.
It stores their reply text so the next email sent to them
will be a contextual follow-up instead of a cold email.

Usage:
    python record_reply.py their@email.com "Their reply text here..."

Or import and call directly:
    from record_reply import record_response
    record_response("their@email.com", "Thanks for reaching out!")
"""

import sys
import os
import re
import json
from datetime import datetime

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
        with open(cf) as f:
            convo = json.load(f)
    else:
        convo = {"emails_sent": 0}

    convo["last_response"] = datetime.now().isoformat()
    convo["response_text"] = response_text.strip()

    with open(cf, "w") as f:
        json.dump(convo, f, indent=2)

    print(f"✅ Response recorded for {recv_email}")
    print(f"   Next email to this person will be a reply-aware follow-up.")

def view_convo(recv_email: str):
    """View conversation history for a recipient."""
    cf = convo_file(recv_email)
    if not os.path.exists(cf):
        print(f"No conversation history for {recv_email}")
        return
    with open(cf) as f:
        convo = json.load(f)
    print(f"\n📨 Conversation history for {recv_email}")
    print(f"   Emails sent : {convo.get('emails_sent', 0)}")
    print(f"   Last reply  : {convo.get('last_response', 'None')}")
    if convo.get("response_text"):
        print(f"   Reply text  : {convo['response_text'][:200]}...")

if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python record_reply.py <email> [reply_text]")
        print("       python record_reply.py their@email.com 'Their reply...'")
        print("       python record_reply.py --view their@email.com")
        sys.exit(1)

    if sys.argv[1] == "--view":
        if len(sys.argv) < 3:
            print("Usage: python record_reply.py --view <email>")
            sys.exit(1)
        view_convo(sys.argv[2])
    else:
        email = sys.argv[1]
        text  = sys.argv[2] if len(sys.argv) > 2 else input("Enter their reply text:\n> ")
        record_response(email, text)