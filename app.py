"""
Aria - WhatsApp AI Super-Bot

Features:
- WhatsApp Cloud API
- Google Gemini AI
- Multi-language conversations
- Image analysis
- PDF/document processing
- Voice message transcription
- Conversation memory
- Commands
- Human handoff detection
- Reactions
- Health check
- Render/Railway compatible

Environment variables required:
    GEMINI_API_KEY
    WHATSAPP_TOKEN
    PHONE_NUMBER_ID
    WEBHOOK_VERIFY_TOKEN

Optional:
    WHATSAPP_API_VERSION
    PORT
"""

import os
import logging
import base64
from datetime import datetime, timedelta

import requests
from flask import Flask, request, jsonify
import google.generativeai as genai


# ============================================================
# CONFIGURATION
# ============================================================

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
)

log = logging.getLogger(__name__)

app = Flask(__name__)


GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "").strip()
WHATSAPP_TOKEN = os.environ.get("WHATSAPP_TOKEN", "").strip()
PHONE_NUMBER_ID = os.environ.get("PHONE_NUMBER_ID", "").strip()
WEBHOOK_VERIFY_TOKEN = os.environ.get(
    "WEBHOOK_VERIFY_TOKEN",
    "mysecrettoken123",
).strip()

# Keep this configurable so the API version can be changed
# from Render without editing the code.
WHATSAPP_API_VERSION = os.environ.get(
    "WHATSAPP_API_VERSION",
    "v20.0",
).strip()

PORT = int(os.environ.get("PORT", "5000"))

WHATSAPP_API_URL = (
    f"https://graph.facebook.com/"
    f"{WHATSAPP_API_VERSION}/"
    f"{PHONE_NUMBER_ID}/messages"
)


# ============================================================
# STARTUP VALIDATION
# ============================================================

log.info("=" * 60)
log.info("Starting Aria WhatsApp AI Bot")
log.info("=" * 60)

if GEMINI_API_KEY:
    log.info("GEMINI_API_KEY: configured")
else:
    log.warning("GEMINI_API_KEY: NOT CONFIGURED")

if WHATSAPP_TOKEN:
    log.info("WHATSAPP_TOKEN: configured")
else:
    log.warning("WHATSAPP_TOKEN: NOT CONFIGURED")

if PHONE_NUMBER_ID:
    log.info("PHONE_NUMBER_ID: configured")
else:
    log.warning("PHONE_NUMBER_ID: NOT CONFIGURED")

log.info(f"WhatsApp API URL: {WHATSAPP_API_URL}")


# ============================================================
# GEMINI CONFIGURATION
# ============================================================

if GEMINI_API_KEY:
    genai.configure(api_key=GEMINI_API_KEY)

    try:
        model = genai.GenerativeModel("gemini-3.6-flash")
        vision_model = genai.GenerativeModel("gemini-3.6-flash")
        log.info("Gemini models initialized successfully")
    except Exception as exc:
        log.exception("Failed to initialize Gemini: %s", exc)
        model = None
        vision_model = None
else:
    model = None
    vision_model = None


# ============================================================
# IN-MEMORY SESSIONS
# ============================================================

sessions = {}

CONTEXT_TTL_MINUTES = 60


def get_session(phone: str) -> dict:
    """
    Get or create a conversation session for a WhatsApp number.
    """

    now = datetime.utcnow()

    if phone not in sessions:
        sessions[phone] = {
            "history": [],
            "lang": "en",
            "last_seen": now,
        }

    else:
        last_seen = sessions[phone].get("last_seen", now)

        if (now - last_seen) > timedelta(
            minutes=CONTEXT_TTL_MINUTES
        ):
            sessions[phone]["history"] = []

        sessions[phone]["last_seen"] = now

    return sessions[phone]


def build_history_text(session: dict) -> str:
    """
    Convert conversation history into text for Gemini.
    """

    history = session.get("history", [])

    if not history:
        return ""

    lines = []

    for item in history[-10:]:
        role = item.get("role", "user")
        content = item.get("content", "")

        if role == "user":
            lines.append(f"User: {content}")
        else:
            lines.append(f"Aria: {content}")

    return "\n".join(lines)


def save_message(
    phone: str,
    role: str,
    content: str,
) -> None:
    """
    Save a conversation message to the current session.
    """

    session = get_session(phone)

    session["history"].append(
        {
            "role": role,
            "content": content,
            "timestamp": datetime.utcnow().isoformat(),
        }
    )

    # Keep memory small.
    session["history"] = session["history"][-20:]


# ============================================================
# SYSTEM PROMPT
# ============================================================

SYSTEM_PROMPT = """
You are Aria, a helpful WhatsApp AI assistant.

Your goals:
- Be friendly, useful and concise.
- Understand natural language.
- Answer questions clearly.
- Help with technology, business, education, writing,
  productivity and general information.
- When appropriate, ask a short clarifying question.
- Do not claim to be human.
- Do not invent facts.
- If you are uncertain, say so.
- Respect the user's language.

The user may communicate in English, Chichewa,
or another language.

Reply in the same language as the user whenever possible.

For health-related questions:
- Provide general informational guidance.
- Do not present yourself as a doctor.
- Encourage appropriate professional medical care
  for serious or urgent symptoms.
- If there is an emergency, advise the user to contact
  local emergency medical services immediately.

Keep WhatsApp responses readable.
Avoid unnecessarily long responses.
"""


# ============================================================
# GEMINI
# ============================================================

def ask_gemini(
    phone: str,
    user_text: str,
    image_data=None,
    mime_type=None,
) -> str:
    """
    Send a message to Gemini and return the response.
    """

    if not model:
        log.error("Gemini model is not configured")
        return (
            "⚠️ Sorry, my AI service is currently unavailable. "
            "Please try again shortly."
        )

    session = get_session(phone)

    history_text = build_history_text(session)

    prompt = f"""
{SYSTEM_PROMPT}

Conversation history:
{history_text}

Current user message:
{user_text}

Respond naturally and helpfully.
"""

    try:
        if image_data is not None:
            prompt_parts = [
                prompt,
                {
                    "mime_type": mime_type or "image/jpeg",
                    "data": image_data,
                },
            ]

            response = vision_model.generate_content(
                prompt_parts,
                generation_config=genai.types.GenerationConfig(
                    max_output_tokens=512,
                    temperature=0.7,
                ),
            )

        else:
            response = model.generate_content(
                prompt,
                generation_config=genai.types.GenerationConfig(
                    max_output_tokens=512,
                    temperature=0.7,
                ),
            )

        reply = getattr(response, "text", None)

        if not reply:
            log.warning("Gemini returned an empty response")

            return (
                "⚠️ I couldn't generate a response right now. "
                "Please try again."
            )

        reply = reply.strip()

        save_message(phone, "user", user_text)
        save_message(phone, "assistant", reply)

        return reply

    except Exception as exc:
        log.exception("Gemini error: %s", exc)

        return (
            "⚠️ I'm having trouble processing that right now. "
            "Please try again in a moment."
        )


# ============================================================
# WHATSAPP API
# ============================================================

def send_whatsapp_message(
    to: str,
    text: str,
):
    """
    Send a text message through WhatsApp Cloud API.
    """

    if not WHATSAPP_TOKEN:
        log.error("WHATSAPP_TOKEN is missing")
        return None

    if not PHONE_NUMBER_ID:
        log.error("PHONE_NUMBER_ID is missing")
        return None

    if not to:
        log.error("Recipient phone number is missing")
        return None

    if not text:
        log.error("Attempted to send an empty WhatsApp message")
        return None

    headers = {
        "Authorization": f"Bearer {WHATSAPP_TOKEN}",
        "Content-Type": "application/json",
    }

    payload = {
        "messaging_product": "whatsapp",
        "recipient_type": "individual",
        "to": to,
        "type": "text",
        "text": {
            "body": text,
            "preview_url": False,
        },
    }

    log.info(
        "Sending WhatsApp message | to=%s | chars=%s",
        to,
        len(text),
    )

    try:
        response = requests.post(
            WHATSAPP_API_URL,
            headers=headers,
            json=payload,
            timeout=15,
        )

        log.info(
            "WhatsApp API response | status=%s | body=%s",
            response.status_code,
            response.text,
        )

        if response.status_code not in (200, 201):
            log.error(
                "WhatsApp send failed | status=%s | body=%s",
                response.status_code,
                response.text,
            )

        return response

    except requests.RequestException as exc:
        log.exception(
            "WhatsApp request failed: %s",
            exc,
        )

        return None


def send_reaction(
    to: str,
    message_id: str,
    emoji: str = "👀",
):
    """
    React to an incoming WhatsApp message.
    """

    if not WHATSAPP_TOKEN or not PHONE_NUMBER_ID:
        log.warning(
            "Cannot send reaction because WhatsApp credentials "
            "are not configured."
        )
        return None

    if not to or not message_id:
        log.warning(
            "Cannot send reaction: missing recipient or message ID."
        )
        return None

    headers = {
        "Authorization": f"Bearer {WHATSAPP_TOKEN}",
        "Content-Type": "application/json",
    }

    payload = {
        "messaging_product": "whatsapp",
        "recipient_type": "individual",
        "to": to,
        "type": "reaction",
        "reaction": {
            "message_id": message_id,
            "emoji": emoji,
        },
    }

    try:
        response = requests.post(
            WHATSAPP_API_URL,
            headers=headers,
            json=payload,
            timeout=10,
        )

        log.info(
            "Reaction API response | status=%s | body=%s",
            response.status_code,
            response.text,
        )

        return response

    except requests.RequestException as exc:
        log.warning(
            "Reaction request failed: %s",
            exc,
        )

        return None


# ============================================================
# MEDIA DOWNLOAD
# ============================================================

def download_media(media_id: str):
    """
    Download WhatsApp media using the WhatsApp Graph API.

    Returns:
        bytes | None
    """

    if not media_id:
        log.error("No media ID supplied")
        return None

    if not WHATSAPP_TOKEN:
        log.error("WHATSAPP_TOKEN is missing")
        return None

    media_url = (
        f"https://graph.facebook.com/"
        f"{WHATSAPP_API_VERSION}/"
        f"{media_id}"
    )

    headers = {
        "Authorization": f"Bearer {WHATSAPP_TOKEN}",
    }

    try:
        log.info(
            "Requesting WhatsApp media metadata | media_id=%s",
            media_id,
        )

        metadata_response = requests.get(
            media_url,
            headers=headers,
            timeout=15,
        )

        log.info(
            "Media metadata response | status=%s | body=%s",
            metadata_response.status_code,
            metadata_response.text,
        )

        if metadata_response.status_code != 200:
            log.error(
                "Could not retrieve media metadata."
            )
            return None

        metadata = metadata_response.json()

        actual_url = metadata.get("url")

        if not actual_url:
            log.error(
                "WhatsApp did not return a media URL."
            )
            return None

        file_response = requests.get(
            actual_url,
            headers=headers,
            timeout=30,
        )

        log.info(
            "Media download response | status=%s | bytes=%s",
            file_response.status_code,
            len(file_response.content),
        )

        if file_response.status_code != 200:
            log.error(
                "Media download failed: %s",
                file_response.text,
            )
            return None

        return file_response.content

    except requests.RequestException as exc:
        log.exception(
            "Media download request failed: %s",
            exc,
        )

        return None

    except Exception as exc:
        log.exception(
            "Unexpected media download error: %s",
            exc,
        )

        return None


# ============================================================
# COMMANDS
# ============================================================

def handle_command(
    phone: str,
    text: str,
):
    """
    Handle built-in bot commands.

    Returns:
        str for a command response
        None if Gemini should handle the message
    """

    lower = text.strip().lower()

    if lower in [
        "/help",
        "help",
        "hi",
        "hello",
        "halo",
        "hola",
        "salut",
        "jambo",
        "mhoro",
    ]:
        return (
            "👋 Hi! I'm *Aria*, your AI assistant.\n\n"
            "I can help you with:\n"
            "🤖 AI questions\n"
            "💻 Programming\n"
            "📚 Education\n"
            "✍️ Writing\n"
            "🌍 Translation\n"
            "🖼️ Image analysis\n"
            "📄 Documents\n"
            "🎙️ Voice messages\n"
            "💡 Ideas and productivity\n\n"
            "Try asking me anything!"
        )

    if lower == "/reset":
        sessions.pop(phone, None)

        return (
            "♻️ Your conversation memory has been reset."
        )

    if lower == "/about":
        return (
            "🤖 *Aria WhatsApp AI*\n\n"
            "I'm an AI-powered WhatsApp assistant "
            "designed to answer questions, analyze content "
            "and help with everyday tasks."
        )

    if lower.startswith("/translate "):
        return None

    return None


# ============================================================
# HUMAN ESCALATION
# ============================================================

def detect_escalation(text: str) -> bool:
    """
    Detect requests to speak to a human.
    """

    lower = text.strip().lower()

    keywords = [
        "speak to human",
        "speak to a human",
        "real person",
        "agent",
        "manager",
        "talk to someone",
        "human support",
        "customer service rep",
        "customer service representative",
        "talk to a human",
    ]

    return any(
        keyword in lower
        for keyword in keywords
    )


# ============================================================
# WEBHOOK VERIFICATION
# ============================================================

@app.route("/webhook", methods=["GET"])
def verify_webhook():
    """
    Meta WhatsApp webhook verification.
    """

    mode = request.args.get("hub.mode")
    token = request.args.get("hub.verify_token")
    challenge = request.args.get("hub.challenge")

    log.info(
        "Webhook verification request | mode=%s | token_match=%s",
        mode,
        token == WEBHOOK_VERIFY_TOKEN,
    )

    if (
        mode == "subscribe"
        and token == WEBHOOK_VERIFY_TOKEN
        and challenge
    ):
        log.info("Webhook verified successfully")
        return challenge, 200

    log.warning("Webhook verification failed")

    return "Forbidden", 403


# ============================================================
# MAIN WEBHOOK
# ============================================================

@app.route("/webhook", methods=["POST"])
def receive_message():
    """
    Receive incoming WhatsApp Cloud API events.
    """

    log.info("=" * 60)
    log.info("INCOMING WEBHOOK REQUEST")
    log.info("=" * 60)

    data = request.get_json(silent=True)

    if not data:
        log.warning("Webhook received no JSON body")
        return "OK", 200

    log.info(
        "Webhook payload received: %s",
        data,
    )

    try:
        entries = data.get("entry", [])

        if not entries:
            log.info("Webhook contains no entries")
            return "OK", 200

        for entry in entries:

            changes = entry.get("changes", [])

            for change in changes:

                value = change.get("value", {})

                # ------------------------------------------------
                # STATUS UPDATES
                # ------------------------------------------------

                if value.get("statuses"):
                    log.info(
                        "Received WhatsApp status update"
                    )

                    # Status updates are not user messages.
                    continue

                # ------------------------------------------------
                # MESSAGES
                # ------------------------------------------------

                messages = value.get("messages", [])

                if not messages:
                    log.info(
                        "Webhook event contains no messages"
                    )
                    continue

                for msg in messages:

                    process_message(msg)

        return "OK", 200

    except Exception as exc:
        log.exception(
            "Webhook processing error: %s",
            exc,
        )

        # Always return 200 to Meta after receiving the event,
        # so that a temporary application error does not cause
        # unnecessary webhook retries.
        return "OK", 200


# ============================================================
# MESSAGE PROCESSOR
# ============================================================

def process_message(msg: dict):
    """
    Process one WhatsApp message.
    """

    if not msg:
        return

    phone = msg.get("from")
    msg_id = msg.get("id")
    msg_type = msg.get("type")

    log.info(
        "MESSAGE RECEIVED | from=%s | id=%s | type=%s",
        phone,
        msg_id,
        msg_type,
    )

    if not phone:
        log.error(
            "Incoming message has no sender phone number"
        )
        return

    if not msg_id:
        log.warning(
            "Incoming message has no message ID"
        )

    # --------------------------------------------------------
    # REACTION
    # --------------------------------------------------------

    if msg_id:
        send_reaction(
            phone,
            msg_id,
            "👀",
        )

    # --------------------------------------------------------
    # TEXT
    # --------------------------------------------------------

    if msg_type == "text":

        text_data = msg.get("text", {})
        text = text_data.get("body", "").strip()

        log.info(
            "TEXT RECEIVED | from=%s | text=%r",
            phone,
            text,
        )

        if not text:
            log.warning(
                "Received an empty text message"
            )
            return

        # --------------------------------------------
        # HUMAN ESCALATION
        # --------------------------------------------

        if detect_escalation(text):

            log.info(
                "Human escalation detected | from=%s",
                phone,
            )

            send_whatsapp_message(
                phone,
                (
                    "I'll connect you to a human agent "
                    "right away! 🙋\n\n"
                    "Please hold on for a moment."
                ),
            )

            return

        # --------------------------------------------
        # BUILT-IN COMMANDS
        # --------------------------------------------

        cmd_reply = handle_command(
            phone,
            text,
        )

        if cmd_reply:

            log.info(
                "Sending built-in command response | from=%s",
                phone,
            )

            response = send_whatsapp_message(
                phone,
                cmd_reply,
            )

            if response is None:
                log.error(
                    "Command response could not be sent"
                )

            return

        # --------------------------------------------
        # GEMINI
        # --------------------------------------------

        log.info(
            "Sending text to Gemini | from=%s",
            phone,
        )

        reply = ask_gemini(
            phone,
            text,
        )

        response = send_whatsapp_message(
            phone,
            reply,
        )

        if response is None:
            log.error(
                "Gemini reply could not be sent"
            )

        return

    # ========================================================
    # IMAGE
    # ========================================================

    if msg_type == "image":

        image = msg.get("image", {})

        media_id = image.get("id")
        caption = image.get(
            "caption",
            "Describe and analyze this image in detail.",
        )

        log.info(
            "IMAGE RECEIVED | from=%s | media_id=%s",
            phone,
            media_id,
        )

        if not media_id:
            send_whatsapp_message(
                phone,
                "⚠️ I couldn't access that image.",
            )
            return

        send_whatsapp_message(
            phone,
            "🔍 Analyzing your image...",
        )

        image_bytes = download_media(media_id)

        if not image_bytes:
            send_whatsapp_message(
                phone,
                (
                    "⚠️ I couldn't download the image. "
                    "Please try sending it again."
                ),
            )
            return

        reply = ask_gemini(
            phone,
            caption,
            image_data=image_bytes,
            mime_type="image/jpeg",
        )

        send_whatsapp_message(
            phone,
            reply,
        )

        return

    # ========================================================
    # DOCUMENT
    # ========================================================

    if msg_type == "document":

        document = msg.get("document", {})

        media_id = document.get("id")
        filename = document.get(
            "filename",
            "document",
        )

        caption = document.get(
            "caption",
            "",
        )

        log.info(
            "DOCUMENT RECEIVED | from=%s | filename=%s | media_id=%s",
            phone,
            filename,
            media_id,
        )

        if not media_id:
            send_whatsapp_message(
                phone,
                "⚠️ I couldn't access that document.",
            )
            return

        send_whatsapp_message(
            phone,
            "📄 I'm processing your document...",
        )

        document_bytes = download_media(media_id)

        if not document_bytes:
            send_whatsapp_message(
                phone,
                (
                    "⚠️ I couldn't download the document. "
                    "Please try sending it again."
                ),
            )
            return

        # --------------------------------------------
        # PDF
        # --------------------------------------------

        if filename.lower().endswith(".pdf"):

            if not model:
                send_whatsapp_message(
                    phone,
                    (
                        "⚠️ The AI service is currently "
                        "unavailable."
                    ),
                )
                return

            try:
                encoded_pdf = base64.b64encode(
                    document_bytes
                ).decode("utf-8")

                prompt = f"""
{SYSTEM_PROMPT}

The user sent a PDF document named:
{filename}

User request:
{caption if caption else "Summarize this document clearly."}

Analyze the PDF and respond helpfully.
"""

                response = model.generate_content(
                    [
                        {
                            "mime_type": "application/pdf",
                            "data": encoded_pdf,
                        },
                        prompt,
                    ],
                    generation_config=genai.types.GenerationConfig(
                        max_output_tokens=1024,
                        temperature=0.5,
                    ),
                )

                reply = getattr(
                    response,
                    "text",
                    None,
                )

                if not reply:
                    reply = (
                        "⚠️ I couldn't analyze the PDF."
                    )

                send_whatsapp_message(
                    phone,
                    reply.strip(),
                )

            except Exception as exc:
                log.exception(
                    "PDF processing error: %s",
                    exc,
                )

                send_whatsapp_message(
                    phone,
                    (
                        "⚠️ I couldn't process that PDF. "
                        "Please try again."
                    ),
                )

            return

        # --------------------------------------------
        # OTHER DOCUMENT TYPES
        # --------------------------------------------

        send_whatsapp_message(
            phone,
            (
                f"📄 I received *{filename}*.\n\n"
                "At the moment, PDF analysis is supported "
                "directly. You can also send me the text "
                "from another document and I'll help."
            ),
        )

        return

    # ========================================================
    # AUDIO / VOICE
    # ========================================================

    if msg_type == "audio":

        audio = msg.get("audio", {})

        media_id = audio.get("id")
        mime_type = audio.get(
            "mime_type",
            "audio/ogg",
        )

        log.info(
            "AUDIO RECEIVED | from=%s | media_id=%s | mime=%s",
            phone,
            media_id,
            mime_type,
        )

        if not media_id:
            send_whatsapp_message(
                phone,
                "⚠️ I couldn't access that voice message.",
            )
            return

        send_whatsapp_message(
            phone,
            "🎙️ I'm listening to your voice message...",
        )

        audio_bytes = download_media(media_id)

        if not audio_bytes:
            send_whatsapp_message(
                phone,
                (
                    "⚠️ I couldn't download your voice "
                    "message. Please try again."
                ),
            )
            return

        if not model:
            send_whatsapp_message(
                phone,
                (
                    "⚠️ The AI service is currently "
                    "unavailable."
                ),
            )
            return

        try:
            encoded_audio = base64.b64encode(
                audio_bytes
            ).decode("utf-8")

            prompt = f"""
{SYSTEM_PROMPT}

This is a voice message from the user.

First understand/transcribe the voice message.
Then respond naturally to what the user said.

Return only the useful response for the user.
"""

            response = model.generate_content(
                [
                    {
                        "mime_type": mime_type,
                        "data": encoded_audio,
                    },
                    prompt,
                ],
                generation_config=genai.types.GenerationConfig(
                    max_output_tokens=768,
                    temperature=0.7,
                ),
            )

            reply = getattr(
                response,
                "text",
                None,
            )

            if not reply:
                reply = (
                    "⚠️ I couldn't understand the voice "
                    "message."
                )

            send_whatsapp_message(
                phone,
                reply.strip(),
            )

        except Exception as exc:
            log.exception(
                "Audio processing error: %s",
                exc,
            )

            send_whatsapp_message(
                phone,
                (
                    "⚠️ I couldn't process that voice "
                    "message. Please try again."
                ),
            )

        return

    # ========================================================
    # LOCATION
    # ========================================================

    if msg_type == "location":

        location = msg.get("location", {})

        latitude = location.get("latitude")
        longitude = location.get("longitude")

        log.info(
            "LOCATION RECEIVED | from=%s | lat=%s | lon=%s",
            phone,
            latitude,
            longitude,
        )

        if not latitude or not longitude:
            send_whatsapp_message(
                phone,
                "⚠️ I couldn't read that location.",
            )
            return

        location_text = (
            f"The user shared a location.\n"
            f"Latitude: {latitude}\n"
            f"Longitude: {longitude}"
        )

        reply = ask_gemini(
            phone,
            location_text,
        )

        send_whatsapp_message(
            phone,
            reply,
        )

        return

    # ========================================================
    # UNSUPPORTED MESSAGE TYPE
    # ========================================================

    log.info(
        "Unsupported WhatsApp message type: %s",
        msg_type,
    )

    send_whatsapp_message(
        phone,
        (
            "⚠️ I received your message, but I don't "
            f"currently support *{msg_type}* messages.\n\n"
            "Please send me a text message and I'll help."
        ),
    )


# ============================================================
# HEALTH CHECK
# ============================================================

@app.route("/health", methods=["GET"])
def health():
    """
    Health check endpoint for Render/Railway.
    """

    return jsonify(
        {
            "status": "alive",
            "bot": "Aria WhatsApp AI",
            "whatsapp_configured": bool(WHATSAPP_TOKEN),
            "phone_number_configured": bool(PHONE_NUMBER_ID),
            "gemini_configured": bool(GEMINI_API_KEY),
            "time": datetime.utcnow().isoformat(),
        }
    ), 200


# ============================================================
# HOME
# ============================================================

@app.route("/", methods=["GET"])
def home():
    return (
        "🤖 Aria WhatsApp AI Bot is running!",
        200,
    )


# ============================================================
# ERROR HANDLERS
# ============================================================

@app.errorhandler(404)
def not_found(error):
    return jsonify(
        {
            "error": "Not found",
        }
    ), 404


@app.errorhandler(500)
def internal_error(error):
    log.exception(
        "Internal server error: %s",
        error,
    )

    return jsonify(
        {
            "error": "Internal server error",
        }
    ), 500


# ============================================================
# START SERVER
# ============================================================

if __name__ == "__main__":

    log.info("=" * 60)
    log.info("ARIA WHATSAPP AI BOT")
    log.info("=" * 60)
    log.info("Starting Flask server...")
    log.info("Port: %s", PORT)
    log.info("Webhook: /webhook")
    log.info("Health: /health")
    log.info("=" * 60)

    app.run(
        host="0.0.0.0",
        port=PORT,
        debug=False,
    )
