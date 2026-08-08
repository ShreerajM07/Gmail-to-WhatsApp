import os
import re
import html as html_lib
import threading
import webbrowser
import imaplib
import socket
import email
from email.header import decode_header
from email.utils import parsedate_to_datetime
from datetime import datetime, timezone
import smtplib

from flask import Flask, render_template, request, redirect, url_for, jsonify

app = Flask(__name__)

# Default sender credentials (updated on login)
SENDER_EMAIL = ''
SENDER_PASSWORD = ''

# How many of the most recent inbox messages to fetch and show.
MAX_EMAILS = 50

# --- Gemini setup -----------------------------------------------------------
# NEVER hardcode API keys in source. Set this in your shell before running:
#   export GEMINI_API_KEY="your-key-here"        (macOS/Linux)
#   setx GEMINI_API_KEY "your-key-here"           (Windows, new terminal after)
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY")

genai = None
GENAI_IMPORT_ERROR = None
try:
    import google.generativeai as genai
    if GEMINI_API_KEY:
        genai.configure(api_key=GEMINI_API_KEY)
except ImportError as e:
    GENAI_IMPORT_ERROR = str(e)


def send_email(recipient_email, subject, message):
    if not SENDER_EMAIL or not SENDER_PASSWORD:
        return {"success": False, "message": "Not logged in. Please sign in first."}
    try:
        server = smtplib.SMTP('smtp.gmail.com', 587, timeout=15)
        server.starttls()
        server.login(SENDER_EMAIL, SENDER_PASSWORD)

        email_message = f"Subject: {subject}\n\n{message}"
        server.sendmail(SENDER_EMAIL, recipient_email, email_message)
        server.quit()
        return {"success": True, "message": "Email sent successfully"}
    except smtplib.SMTPAuthenticationError:
        return {
            "success": False,
            "message": (
                "Gmail rejected the login. Make sure you're using a Google "
                "App Password (not your normal password) and that 2-Step "
                "Verification is enabled: https://myaccount.google.com/apppasswords"
            ),
        }
    except (socket.timeout, smtplib.SMTPServerDisconnected, ConnectionError):
        return {"success": False, "message": "Could not reach Gmail's SMTP server. Check your internet connection."}
    except Exception as e:
        return {"success": False, "message": str(e)}


def _format_relative_time(date_header):
    """Turn an email's Date header into a short relative label like '2h ago' or 'Aug 5'."""
    if not date_header:
        return ""
    try:
        sent = parsedate_to_datetime(date_header)
        if sent.tzinfo is None:
            sent = sent.replace(tzinfo=timezone.utc)
        now = datetime.now(timezone.utc)
        delta = now - sent
        seconds = delta.total_seconds()

        if seconds < 60:
            return "Just now"
        if seconds < 3600:
            return f"{int(seconds // 60)}m ago"
        if seconds < 86400:
            return f"{int(seconds // 3600)}h ago"
        if seconds < 86400 * 7:
            return f"{int(seconds // 86400)}d ago"
        return sent.strftime("%b %d").replace(" 0", " ")
    except Exception:
        return ""


def _decode_mime_header(raw_header, default=""):
    """Decode a MIME-encoded header (Subject/From/etc.) into plain readable text."""
    if not raw_header:
        return default
    decoded_parts = decode_header(raw_header)
    result = ""
    for text, encoding in decoded_parts:
        if isinstance(text, bytes):
            result += text.decode(encoding or "utf-8", errors="replace")
        else:
            result += text
    return result


def _strip_html(raw_html):
    """Turn HTML email content into plain readable text (no tags)."""
    text = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", "", raw_html)
    text = re.sub(r"(?i)<br\s*/?>", "\n", text)
    text = re.sub(r"(?i)</p>", "\n\n", text)
    text = re.sub(r"(?s)<[^>]+>", "", text)
    text = html_lib.unescape(text)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n[ \t]*\n[ \t]*\n+", "\n\n", text)
    return text.strip()


def _decode_email_body(part_or_msg):
    """Decode a message/part body, falling back gracefully on bad encodings."""
    charset = part_or_msg.get_content_charset() or "utf-8"
    raw = part_or_msg.get_payload(decode=True) or b""
    try:
        return raw.decode(charset, errors="replace")
    except (LookupError, TypeError):
        return raw.decode("utf-8", errors="replace")


def check_inbox(username, password):
    emails = []
    if not username or not password:
        return emails

    try:
        socket.setdefaulttimeout(10)
        mail = imaplib.IMAP4_SSL('imap.gmail.com', 993)
        mail.login(username, password)
        mail.select('inbox')

        status, messages = mail.search(None, 'ALL')
        if status != 'OK':
            mail.logout()
            return emails

        mail_ids = messages[0].split()
        if not mail_ids:
            mail.logout()
            return emails

        latest_mail_ids = mail_ids[-MAX_EMAILS:]
        for mail_id in reversed(latest_mail_ids):  # newest first
            status, data = mail.fetch(mail_id, '(RFC822)')
            if status != 'OK' or not data or not data[0]:
                continue
            raw_email = data[0][1]
            msg = email.message_from_bytes(raw_email)

            # Decode the subject and sender name safely (handles MIME encoded-word headers)
            subject = _decode_mime_header(msg.get("Subject"), default="(no subject)")
            from_ = _decode_mime_header(msg.get("From"), default="(unknown sender)")
            time_label = _format_relative_time(msg.get("Date"))

            # Extract the body: prefer text/plain, fall back to text/html (tags stripped)
            body = ""
            html_body = ""
            if msg.is_multipart():
                for part in msg.walk():
                    content_disposition = str(part.get("Content-Disposition", ""))
                    if "attachment" in content_disposition:
                        continue
                    if part.get_content_type() == "text/plain" and not body:
                        body = _decode_email_body(part)
                    elif part.get_content_type() == "text/html" and not html_body:
                        html_body = _decode_email_body(part)
                if not body and html_body:
                    body = _strip_html(html_body)
            else:
                raw_body = _decode_email_body(msg)
                body = _strip_html(raw_body) if msg.get_content_type() == "text/html" else raw_body

            emails.append({
                'from': from_,
                'subject': subject,
                'body': (body[:50] + '...') if len(body) > 50 else body,
                'full_body': body,
                'time': time_label or "Recent",
            })

        mail.logout()

    except imaplib.IMAP4.error as e:
        print(f"IMAP login/error: {e}")
    except Exception as e:
        print(f"Error fetching emails: {e}")

    return emails


@app.route('/')
def login():
    return render_template('login.html')


@app.route('/login', methods=['POST'])
def login_post():
    global SENDER_EMAIL, SENDER_PASSWORD
    SENDER_EMAIL = (request.form.get('sender_email') or '').strip()
    SENDER_PASSWORD = (request.form.get('sender_password') or '').strip()

    if not SENDER_EMAIL or not SENDER_PASSWORD:
        return render_template('login.html', error="Please provide both email and password.")

    # Verify the credentials actually work before sending the user onward.
    try:
        socket.setdefaulttimeout(10)
        test_conn = imaplib.IMAP4_SSL('imap.gmail.com', 993)
        test_conn.login(SENDER_EMAIL, SENDER_PASSWORD)
        test_conn.logout()
    except imaplib.IMAP4.error:
        return render_template(
            'login.html',
            error="Login failed. Use a Google App Password, and make sure IMAP is enabled in Gmail settings."
        )
    except Exception as e:
        return render_template('login.html', error=f"Could not connect to Gmail: {e}")

    return redirect(url_for('index'))


@app.route('/logout')
def logout():
    global SENDER_EMAIL, SENDER_PASSWORD
    SENDER_EMAIL = ''
    SENDER_PASSWORD = ''
    return redirect(url_for('login'))


@app.route('/home')
def index():
    emails = check_inbox(SENDER_EMAIL, SENDER_PASSWORD)
    return render_template('index2.html', emails=emails)


@app.route('/send')
def send_email_page():
    return render_template('index1.html')


@app.route('/send-email', methods=['POST'])
def send_email_route():
    data = request.form
    recipient_email = data.get('recipient_email')
    subject = data.get('subject')
    message = data.get('message')

    if not (recipient_email and subject and message):
        return jsonify({"success": False, "message": "All fields are required."}), 400

    result = send_email(recipient_email, subject, message)
    return jsonify(result)


@app.route('/generate-response', methods=['POST'])
def generate_response():
    input_message = request.form.get("input_message")

    if genai is None:
        return jsonify(
            success=False,
            response=f"google-generativeai package not installed ({GENAI_IMPORT_ERROR}). Run: pip install google-generativeai"
        )
    if not GEMINI_API_KEY:
        return jsonify(
            success=False,
            response="GEMINI_API_KEY environment variable is not set. See the top of app.py for instructions."
        )
    if not input_message:
        return jsonify(success=False, response="Please enter a prompt.")

    try:
        model = genai.GenerativeModel(
            model_name="gemini-1.5-flash",
            generation_config={
                "temperature": 1,
                "top_p": 0.95,
                "top_k": 40,
                "max_output_tokens": 8192,
            }
        )
        chat_session = model.start_chat(history=[])
        response = chat_session.send_message(input_message)
        return jsonify(success=True, response=response.text)
    except Exception as e:
        print(f"Error generating response: {e}")
        return jsonify(success=False, response=f"Error generating response: {str(e)}")


def _open_browser_when_ready(port=5000):
    """Wait until the dev server is actually accepting connections, then open the tab."""
    for _ in range(50):  # up to ~5 seconds
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                break
        except OSError:
            threading.Event().wait(0.1)
    webbrowser.open(f'http://127.0.0.1:{port}')


if __name__ == '__main__':
    threading.Thread(target=_open_browser_when_ready, daemon=True).start()
    app.run(debug=True, use_reloader=False)
