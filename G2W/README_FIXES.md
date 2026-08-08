# What was wrong & what I changed

## 1. Hardcoded API key (security issue — fix this everywhere it was shared)
`app.py` had a live Gemini API key committed in plaintext. **Revoke that key in Google AI Studio and generate a new one.** The fixed app now reads it from an environment variable instead:

```bash
export GEMINI_API_KEY="your-new-key-here"      # macOS/Linux
setx GEMINI_API_KEY "your-new-key-here"        # Windows (restart terminal after)
```

If the app still can't find the key, `/generate-response` now returns a clear error message telling you so, instead of failing silently or crashing on import.

## 2. Missing `google-generativeai` package
If that package wasn't installed, the whole app used to crash on startup before Flask even started. Now the import is wrapped safely — the app still starts, and only the AI-reply feature reports an error (with the exact `pip install` command to run).

Install everything with:
```bash
pip install -r requirements.txt
```

## 3. Gmail login failures weren't explained
Gmail requires:
- **2-Step Verification turned on**
- A **Google App Password** (not your normal password) — generate one at https://myaccount.google.com/apppasswords
- **IMAP enabled**: Gmail Settings → See all settings → Forwarding and POP/IMAP → Enable IMAP

The login route now actually tests the IMAP login before letting you into the app, and shows a specific error message if it fails, instead of silently logging you in with bad credentials and only failing later on `/home`.

## 4. Inbox fetching could crash on certain emails
The original code assumed every email body was valid UTF-8 (`raw_email.decode("utf-8")` / `.decode()` with no error handling). Any email with different encoding would throw an exception, which was caught by a broad `except` and silently returned an empty inbox — with just a `print()` in the terminal so you'd have no idea why. Now it decodes using each message's own charset and falls back gracefully instead of crashing.

## 5. Browser opened before the server was ready
`webbrowser.open(...)` used to fire immediately, often before Flask had actually started listening, causing "site can't be reached" on the first load. It now polls the port until the server responds before opening the tab.

## 6. Minor robustness
- Emails now sort newest-first.
- Skips attachment parts when looking for the plain-text body.
- Added timeouts to SMTP/IMAP connections so a network hang doesn't freeze the app indefinitely.

## Update: cleaner full-message view

- **Decoded sender names properly.** Emails with encoded subject lines/sender names (the `=?UTF-8?B?...?=` gibberish you saw for the Ajio email) are now decoded into normal readable text.
- **No more raw HTML tags in the body.** If a message only has an HTML part (no plain-text version), the app now strips the tags and converts it to clean readable text instead of showing `<div>`, `<br>`, etc. literally.
- **Expanded message view now shows just Subject + Content** — removed the generic "Full Message" label and any extra metadata clutter.

## Update: rebrand + UI cleanup (latest pass)

- **Renamed to "G2W"** everywhere (page titles, logo in the topbar on login, inbox, and compose).
- **Removed non-functional buttons**: the "Starred", "Sent" (it just duplicated the Compose link and was mislabeled), and "Trash" sidebar links went nowhere (`href="#"`) — removed. The decorative Calendar/Notes/Tasks/Contacts icon strip on the right and the do-nothing "Settings" gear were removed too. "Select All" toggled a CSS class with no actual bulk action behind it, so it's gone. Also deleted `templates/index.html`, an orphaned draft page no route ever pointed to.
- **Real timestamps**: each email now shows an actual relative time ("2m ago", "3h ago", "Aug 5") computed from its `Date` header, instead of a hardcoded "Recent" label on every message.
- **More messages fetched**: the inbox now pulls up to the 50 most recent emails (was hardcoded to 5) — see `MAX_EMAILS` near the top of `app.py` if you want to raise or lower that.
- **Reading a message is clearer**: clicking a row now expands it in place to show the full message (previously this required an undiscoverable double-click). Clicking again collapses it.
- **Working logout**: a logout icon in the inbox topbar and a "Log out" link in the sidebar (and on the Compose page) now hit `/logout`, which clears the stored Gmail credentials and sends you back to the sign-in page.

## Running it
```bash
pip install -r requirements.txt
export GEMINI_API_KEY="your-new-key"
python app.py
```
