"""Logica principal del bot de inventario (texto e imagen)."""

import io
import json
import logging
import time
from typing import Optional

import google.generativeai as genai
import requests
from PIL import Image
from sqlalchemy import text
from sqlalchemy.orm import Session

from .config import get_settings

logger = logging.getLogger(__name__)
settings = get_settings()

_model = None

MSG_SIN_ACCION = "Solo puedo procesar ingresos o consultas de stock."
MSG_SALUDO = (
    "Hola! Soy Stocky, tu asistente de inventario.\n"
    "Podes cargar stock ('cargue 5 cocas'), vender ('vendi 2 termos'), "
    "consultar ('que tengo?') o mandarme una foto del producto.\n"
    "En que te ayudo?"
)
MSG_AYUDA = (
    "Soy Stocky y te ayudo a manejar tu inventario por WhatsApp.\n\n"
    "- Cargar stock: 'cargue 5 cocas'\n"
    "- Descontar por venta: 'vendi 2 termos'\n"
    "- Consultar todo: 'que tengo?'\n"
    "- Foto de un producto: la analizo y la cargo sola.\n\n"
    "Escribime cuando quieras."
)
MSG_IGNORAR = (
    "No entendi eso. Podes cargar stock ('cargue 5 cocas'), vender "
    "('vendi 2 termos'), consultar ('que tengo?') o mandarme una foto del "
    "producto."
)
MSG_ERROR = (
    "No pude procesar eso ahora mismo. Intenta de nuevo en unos segundos."
)
MSG_MEDIA_NO_SOPORTADO = (
    "Por ahora solo puedo leer texto, fotos y audios. "
    "Mandame el producto escrito, en una foto o en un audio."
)


def get_model():
    """Inicializa Gemini de forma perezosa (no falla si no hay env en tests)."""
    global _model
    if _model is None:
        genai.configure(api_key=settings.GEMINI_API_KEY)
        _model = genai.GenerativeModel(settings.GEMINI_MODEL)
    return _model


def _generate_content(content):
    """Llama a Gemini con un presupuesto total de tiempo y un reintento.

    Reparte GEMINI_TIMEOUT_SECONDS entre 2 intentos. Asi el primer mensaje
    tras un arranque en frio (que suele dar 504) tiene una segunda chance sin
    pasarse del limite de ~15s de Twilio.
    """
    attempts = 2
    deadline = time.monotonic() + settings.GEMINI_TIMEOUT_SECONDS
    last_exc: Optional[Exception] = None
    for attempt in range(attempts):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        per_attempt = remaining / (attempts - attempt)
        try:
            return get_model().generate_content(
                content,
                generation_config={"response_mime_type": "application/json"},
                request_options={"timeout": max(1.0, per_attempt)},
            )
        except Exception as exc:  # noqa: BLE001
            last_exc = exc
            logger.warning("Gemini intento %d fallo: %s", attempt + 1, exc)
    raise last_exc or RuntimeError("Gemini sin intentos disponibles")


# ==========================================
# UTILIDADES
# ==========================================


def normalize_name(name: str) -> str:
    """Normaliza el nombre de un producto para comparar sin duplicados."""
    return " ".join(name.strip().lower().split())


def truncate_reply(message: str, limit: Optional[int] = None) -> str:
    """Recorta respuestas largas para no superar el limite de WhatsApp."""
    limit = limit or settings.MAX_REPLY_CHARS
    if len(message) <= limit:
        return message
    return message[: limit - 25] + "\n... (lista recortada)"


def extract_json_from_text(text_content: str):
    """Extrae el JSON de la respuesta de Gemini."""
    try:
        parsed = json.loads(text_content.strip())
        if isinstance(parsed, list):
            return {"accion": "LOTE", "productos": parsed}
        return parsed
    except Exception as exc:  # noqa: BLE001
        logger.error("Error parseando JSON de la IA: %s", exc)
        return {"accion": "ERROR"}


# ==========================================
# PROMPTS
# ==========================================

PROMPT_IMAGEN = """
Eres un extractor de datos de inventario. No converses. Solo responde JSON.

Analiza la imagen y extrae cada producto visible con su cantidad.

Reglas:
- Si un producto no tiene cantidad visible, asume 1.
- Si hay UN solo producto: {"accion": "ACTUALIZAR", "producto": "Nombre Exacto", "cantidad": 1, "motivo": "entrada"}
- Si hay VARIOS productos: {"accion": "LOTE", "productos": [{"producto": "Nombre", "cantidad": 1, "motivo": "entrada"}, {"producto": "Nombre 2", "cantidad": 3, "motivo": "entrada"}]}
- Si la imagen es borrosa, ilegible o no podes identificar el producto con certeza: {"accion": "RECHAZAR", "motivo": "No pude identificar el producto. Envia una foto mas clara y de cerca."}
- Si la imagen no tiene relacion con productos o inventario: {"accion": "IGNORAR"}
- Si es una consulta de stock: {"accion": "CONSULTAR"}

Nunca inventes datos. Si no estas seguro, usa RECHAZAR.
"""

PROMPT_TEXTO = """
Eres un extractor de datos de inventario. No converses. Solo responde JSON.

Extrae producto (nombre exacto del SKU) y cantidad del siguiente mensaje.

Reglas:
- Si el usuario menciona un producto sin cantidad explicita, asume 1.
- Si el usuario indica una venta, resta o salida (vendi, saque, reste, descuente, salida): usa "motivo": "salida" con la cantidad.
  Ejemplo: "vendi 2 termos" -> {"accion": "ACTUALIZAR", "producto": "termos", "cantidad": 2, "motivo": "salida"}
  Ejemplo: "vendi 2 termos y 3 cocas" -> {"accion": "LOTE", "productos": [{"producto": "termos", "cantidad": 2, "motivo": "salida"}, {"producto": "cocas", "cantidad": 3, "motivo": "salida"}]}
- Si hay UN solo producto: {"accion": "ACTUALIZAR", "producto": "Nombre Exacto", "cantidad": 1, "motivo": "entrada"}
- Si hay VARIOS productos: {"accion": "LOTE", "productos": [{"producto": "Nombre", "cantidad": 1, "motivo": "entrada"}, {"producto": "Nombre 2", "cantidad": 3, "motivo": "entrada"}]}
- Si el mensaje es ambiguo y no podes determinar el producto: {"accion": "RECHAZAR", "motivo": "No entendi el producto. Escribilo de nuevo con nombre y cantidad."}
- Si el mensaje es SOLO un saludo (hola, buenas, buen dia): {"accion": "SALUDO"}
- Si pregunta que haces, como usarte o pide ayuda: {"accion": "AYUDA"}
- Si el mensaje es completamente irrelevante: {"accion": "IGNORAR"}
- Si es una consulta de stock: {"accion": "CONSULTAR"}. Si nombra un producto puntual, agrega "producto": "cuantas cocas tengo?" -> {"accion": "CONSULTAR", "producto": "cocas"}

Prioridad: si el mensaje incluye un producto, prioriza la accion de inventario aunque empiece con un saludo (ej: "hola, cargue 5 cocas" es ACTUALIZAR, no SALUDO).

Nunca inventes datos. Si no estas seguro, usa RECHAZAR.

Mensaje: "{text_msg}"
"""

PROMPT_AUDIO = """
Eres un asistente de inventario. Escucha el audio (en espanol) y responde SOLO JSON.

Interpreta lo que dice el usuario y devolve la misma accion que usarias para texto:
- Cargar stock: {"accion": "ACTUALIZAR", "producto": "Nombre", "cantidad": 1, "motivo": "entrada"}
- Vender, restar o sacar stock: {"accion": "ACTUALIZAR", "producto": "Nombre", "cantidad": 1, "motivo": "salida"}
- Varios productos: {"accion": "LOTE", "productos": [{"producto": "Nombre", "cantidad": 1, "motivo": "entrada"}]}
- Consulta de stock: {"accion": "CONSULTAR"} (agrega "producto" si nombra uno)
- Saludo: {"accion": "SALUDO"}
- Pide ayuda: {"accion": "AYUDA"}
- No se entiende, es ruido o no es de inventario: {"accion": "IGNORAR"}

Nunca inventes datos. Si no estas seguro, usa IGNORAR.
"""


# ==========================================
# PROCESAMIENTO CON GEMINI
# ==========================================


def _fetch_media_bytes(media_url: str) -> bytes:
    """Descarga el adjunto desde Twilio, con timeout y tope de tamano."""
    response = requests.get(
        media_url,
        timeout=settings.IMAGE_TIMEOUT_SECONDS,
        stream=True,
    )
    response.raise_for_status()
    return response.raw.read(settings.MAX_IMAGE_BYTES + 1, decode_content=True)


def analyze_image_with_gemini(image_url: str) -> dict:
    """Descarga la imagen desde Twilio y la procesa con Gemini."""
    try:
        image_bytes = _fetch_media_bytes(image_url)
        if len(image_bytes) > settings.MAX_IMAGE_BYTES:
            return {
                "accion": "RECHAZAR",
                "motivo": "La imagen es demasiado grande. Envia una foto mas liviana.",
            }

        img = Image.open(io.BytesIO(image_bytes))
        result = _generate_content([PROMPT_IMAGEN, img])
        return extract_json_from_text(result.text)
    except Exception as exc:  # noqa: BLE001
        logger.error("Error procesando imagen: %s", exc)
        return {"accion": "ERROR"}


def analyze_audio_with_gemini(audio_url: str, mime_type: str) -> dict:
    """Descarga el audio desde Twilio y lo procesa con Gemini (entrada nativa)."""
    try:
        audio_bytes = _fetch_media_bytes(audio_url)
        if len(audio_bytes) > settings.MAX_IMAGE_BYTES:
            return {
                "accion": "RECHAZAR",
                "motivo": "El audio es demasiado largo. Mandame uno mas corto.",
            }

        result = _generate_content(
            [PROMPT_AUDIO, {"mime_type": mime_type, "data": audio_bytes}]
        )
        return extract_json_from_text(result.text)
    except Exception as exc:  # noqa: BLE001
        logger.error("Error procesando audio: %s", exc)
        return {"accion": "ERROR"}


def analyze_text_with_gemini(text_msg: str) -> dict:
    """Procesa el mensaje de texto libre con Gemini."""
    try:
        prompt = PROMPT_TEXTO.replace("{text_msg}", text_msg)
        result = _generate_content(prompt)
        return extract_json_from_text(result.text)
    except Exception as exc:  # noqa: BLE001
        logger.error("Error procesando texto: %s", exc)
        return {"accion": "ERROR"}


# ==========================================
# STORE E IDEMPOTENCIA
# ==========================================


def get_or_create_store(db: Session, phone_number: str) -> int:
    """Busca o crea la tienda. El commit se hace al final del handler.

    Insert con ON CONFLICT para tolerar dos mensajes simultaneos del mismo numero.
    """
    inserted = db.execute(
        text(
            "INSERT INTO stores (phone_number) VALUES (:num) "
            "ON CONFLICT (phone_number) DO NOTHING RETURNING id"
        ),
        {"num": phone_number},
    ).fetchone()
    if inserted:
        return inserted[0]

    existing = db.execute(
        text("SELECT id FROM stores WHERE phone_number = :num"),
        {"num": phone_number},
    ).fetchone()
    return existing[0]


def try_mark_processed(
    db: Session, message_sid: Optional[str], store_id: int, phone_number: str
) -> bool:
    """Marca el mensaje como procesado. Devuelve False si ya estaba procesado.

    ON CONFLICT evita el error de clave duplicada si Twilio reintenta en paralelo.
    """
    if not message_sid:
        return True

    inserted = db.execute(
        text(
            "INSERT INTO processed_messages (message_sid, store_id, phone_number) "
            "VALUES (:sid, :store_id, :phone) "
            "ON CONFLICT (message_sid) DO NOTHING RETURNING id"
        ),
        {"sid": message_sid, "store_id": store_id, "phone": phone_number},
    ).fetchone()
    return inserted is not None


# ==========================================
# LOGICA DE ACTUALIZACION DE STOCK
# ==========================================


def process_stock_update(
    db: Session, store_id: int, prod_name: str, qty, motivo: str
) -> str:
    """Procesa un update de stock individual. Retorna el mensaje de respuesta."""
    if not isinstance(prod_name, str) or not prod_name.strip():
        return "No pude identificar el producto."
    prod_name = prod_name.strip()[:255]

    try:
        qty = abs(int(qty))
    except (TypeError, ValueError):
        qty = 1
    qty = min(max(qty, 1), 1_000_000)

    es_salida = motivo == "salida"
    qty_change = -qty if es_salida else qty
    normalized = normalize_name(prod_name)

    # Update atomico: aplica el delta solo si el resultado no queda negativo.
    updated = db.execute(
        text(
            "UPDATE products SET stock_quantity = stock_quantity + :delta "
            "WHERE store_id = :sid AND name_normalized = :name "
            "AND stock_quantity + :delta >= 0 "
            "RETURNING id"
        ),
        {"delta": qty_change, "sid": store_id, "name": normalized},
    ).fetchone()

    if updated is not None:
        product_id = updated[0]
    else:
        existing = db.execute(
            text(
                "SELECT stock_quantity FROM products "
                "WHERE store_id = :sid AND name_normalized = :name"
            ),
            {"sid": store_id, "name": normalized},
        ).fetchone()
        if existing:
            return (
                f"No podes sacar {qty} de {prod_name}: "
                f"solo hay {existing[0]} en stock."
            )
        if qty_change < 0:
            return f"'{prod_name}' no existe en tu inventario."

        # Primera carga: insert atomico. Si otro proceso lo creo primero,
        # reintenta el update para no perder el movimiento.
        product_id = db.execute(
            text(
                "INSERT INTO products (store_id, name, name_normalized, stock_quantity) "
                "VALUES (:sid, :name, :normalized, :qty) "
                "ON CONFLICT (store_id, name_normalized) DO NOTHING RETURNING id"
            ),
            {
                "sid": store_id,
                "name": prod_name,
                "normalized": normalized,
                "qty": qty_change,
            },
        ).scalar()
        if product_id is None:
            db.execute(
                text(
                    "UPDATE products SET stock_quantity = stock_quantity + :delta "
                    "WHERE store_id = :sid AND name_normalized = :name"
                ),
                {"delta": qty_change, "sid": store_id, "name": normalized},
            )

    db.execute(
        text(
            "INSERT INTO stock_movements "
            "(store_id, product_id, quantity_change, movement_type) "
            "VALUES (:sid, :pid, :change, :mtype)"
        ),
        {
            "sid": store_id,
            "pid": product_id,
            "change": qty_change,
            "mtype": "entrada" if not es_salida else "salida",
        },
    )

    emoji = "Registrado" if not es_salida else "Descontado"
    return f"{emoji}: {qty} de {prod_name}"


# ==========================================
# HANDLER PRINCIPAL
# ==========================================


def handle_incoming_message(
    db: Session,
    sender_number: str,
    text_message: str,
    media_url: Optional[str] = None,
    message_sid: Optional[str] = None,
    media_type: Optional[str] = None,
) -> str:
    store_id = get_or_create_store(db, sender_number)

    # Idempotencia: evitar procesar dos veces el mismo mensaje por reintentos.
    if not try_mark_processed(db, message_sid, store_id, sender_number):
        db.commit()
        return ""

    if media_url:
        if media_type and media_type.startswith("audio/"):
            extracted = analyze_audio_with_gemini(media_url, media_type)
        elif media_type and not media_type.startswith("image/"):
            db.commit()
            return MSG_MEDIA_NO_SOPORTADO
        else:
            extracted = analyze_image_with_gemini(media_url)
    elif text_message:
        extracted = analyze_text_with_gemini(text_message)
    else:
        db.commit()
        return MSG_SIN_ACCION

    if isinstance(extracted, dict):
        extracted_list = [extracted]
    elif isinstance(extracted, list):
        extracted_list = extracted
    else:
        logger.error("Formato inesperado de la IA: %s", type(extracted))
        db.commit()
        return MSG_ERROR

    responses: list[str] = []

    for item in extracted_list:
        if not isinstance(item, dict):
            continue
        accion = item.get("accion")

        if accion == "ACTUALIZAR":
            responses.append(
                process_stock_update(
                    db,
                    store_id,
                    item.get("producto", ""),
                    item.get("cantidad", 1),
                    item.get("motivo", "entrada"),
                )
            )

        elif accion == "LOTE":
            for sub_item in item.get("productos") or []:
                if not isinstance(sub_item, dict):
                    continue
                responses.append(
                    process_stock_update(
                        db,
                        store_id,
                        sub_item.get("producto", ""),
                        sub_item.get("cantidad", 1),
                        sub_item.get("motivo", "entrada"),
                    )
                )

        elif accion == "CONSULTAR":
            consulta = item.get("producto")
            if isinstance(consulta, str) and consulta.strip():
                norm = normalize_name(consulta)
                products = db.execute(
                    text(
                        "SELECT name, stock_quantity FROM products "
                        "WHERE store_id = :sid AND name_normalized LIKE :pat "
                        "ORDER BY name"
                    ),
                    {"sid": store_id, "pat": f"%{norm}%"},
                ).fetchall()
                if not products:
                    responses.append(
                        f"No encontre '{consulta}' en tu inventario."
                    )
                else:
                    responses.append(
                        "\n".join(f"{p[0]}: {p[1]}" for p in products)
                    )
            else:
                products = db.execute(
                    text(
                        "SELECT name, stock_quantity FROM products "
                        "WHERE store_id = :sid ORDER BY name"
                    ),
                    {"sid": store_id},
                ).fetchall()

                if not products:
                    responses.append("Tu inventario esta vacio.")
                else:
                    stock_list = "*Tu Inventario:*\n"
                    for prod in products:
                        stock_list += f"- {prod[0]}: {prod[1]}\n"
                    responses.append(stock_list)

        elif accion == "RECHAZAR":
            responses.append(
                item.get(
                    "motivo",
                    "No pude procesar eso. Intenta de nuevo con una foto mas clara "
                    "o un mensaje mas especifico.",
                )
            )

        elif accion == "SALUDO":
            responses.append(MSG_SALUDO)

        elif accion == "AYUDA":
            responses.append(MSG_AYUDA)

        elif accion == "IGNORAR":
            responses.append(MSG_IGNORAR)

        elif accion == "ERROR":
            responses.append(MSG_ERROR)

        else:
            logger.warning("Accion no reconocida de la IA: %s", item)
            responses.append(MSG_IGNORAR)

    db.commit()

    if not responses:
        return MSG_ERROR
    return truncate_reply("\n".join(responses))
