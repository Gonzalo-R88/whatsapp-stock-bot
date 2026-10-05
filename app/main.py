"""API FastAPI de Stocky: webhook de WhatsApp (Twilio)."""

import html
import logging
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import PlainTextResponse
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool
from twilio.request_validator import RequestValidator

from . import bot
from .config import get_settings
from .database import get_db

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)
settings = get_settings()


def _validate_config() -> None:
    missing = settings.missing_required()
    if missing:
        raise RuntimeError("Configuracion incompleta. Faltan: " + ", ".join(missing))
    if settings.TWILIO_VALIDATE_SIGNATURE and not settings.TWILIO_AUTH_TOKEN:
        logger.warning(
            "TWILIO_VALIDATE_SIGNATURE esta activo pero falta TWILIO_AUTH_TOKEN: "
            "los webhooks seran rechazados."
        )


@asynccontextmanager
async def lifespan(_app: FastAPI):
    _validate_config()
    yield


app = FastAPI(
    title="Stocky - WhatsApp Inventory Bot", version="1.0.0", lifespan=lifespan
)


def _public_url(request: Request) -> str:
    """Reconstruye la URL publica firmada por Twilio (soporta proxies/ngrok)."""
    proto = request.headers.get("x-forwarded-proto", request.url.scheme)
    host = request.headers.get("host", request.url.netloc)
    url = f"{proto}://{host}{request.url.path}"
    if request.url.query:
        url += f"?{request.url.query}"
    return url


def _valid_twilio_signature(request: Request, form_data: dict) -> bool:
    if not settings.TWILIO_VALIDATE_SIGNATURE:
        return True
    if not settings.TWILIO_AUTH_TOKEN:
        return False
    signature = request.headers.get("X-Twilio-Signature", "")
    validator = RequestValidator(settings.TWILIO_AUTH_TOKEN)
    return validator.validate(_public_url(request), form_data, signature)


@app.get("/")
def read_root():
    return {"status": "ok", "service": "stocky", "version": app.version}


@app.get("/healthz")
def healthz():
    return {"status": "ok"}


@app.post("/webhook")
async def twilio_webhook(request: Request, db: Session = Depends(get_db)):
    form_data = dict(await request.form())

    if not _valid_twilio_signature(request, form_data):
        logger.warning("Webhook rechazado: firma de Twilio invalida.")
        raise HTTPException(status_code=403, detail="Invalid signature")

    sender = form_data.get("From", "")
    body = form_data.get("Body", "")
    try:
        num_media = int(form_data.get("NumMedia", 0) or 0)
    except ValueError:
        num_media = 0
    message_sid = form_data.get("MessageSid") or form_data.get("SmsMessageSid")

    sender_number = sender.split(":")[1] if sender.startswith("whatsapp:") else sender
    if not sender_number:
        raise HTTPException(status_code=400, detail="Missing From number")

    media_url = form_data.get("MediaUrl0") if num_media > 0 else None
    media_type = form_data.get("MediaContentType0") if num_media > 0 else None

    # El procesamiento (Gemini + DB) es sincrono y lento: va a un thread para
    # no bloquear el event loop ni al resto de las requests.
    response_text = await run_in_threadpool(
        bot.handle_incoming_message,
        db,
        sender_number,
        body,
        media_url,
        message_sid,
        media_type,
    )

    # Mensaje duplicado: se responde vacio para que Twilio no reintente.
    if not response_text:
        return PlainTextResponse(
            '<?xml version="1.0" encoding="UTF-8"?><Response></Response>',
            media_type="text/xml",
        )

    safe_response = html.escape(response_text)
    twiml_response = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        f"<Response><Message>{safe_response}</Message></Response>"
    )
    return PlainTextResponse(twiml_response, media_type="text/xml")
