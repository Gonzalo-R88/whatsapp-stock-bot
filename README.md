# Stocky - Bot de inventario por WhatsApp

Bot que permite a un negocio gestionar su inventario conversando por WhatsApp:
se le escribe o se le manda una foto de un producto y la IA (Google Gemini)
extrae producto y cantidad, actualiza el stock en PostgreSQL y responde.
Tambien responde consultas de inventario.

## Stack

- **API:** FastAPI + Uvicorn
- **Base de datos:** PostgreSQL (Supabase) + SQLAlchemy + Alembic
- **IA:** Google Gemini (`gemini-2.5-flash`)
- **Mensajeria:** WhatsApp via Twilio

## Requisitos

- Python 3.11 o superior
- PostgreSQL (local o Supabase)
- Cuenta de Twilio con WhatsApp Sandbox
- API key de Google Gemini

## Instalacion

```bash
python -m venv .venv
# Windows (PowerShell):
.\.venv\Scripts\activate
# Linux / macOS:
source .venv/bin/activate

pip install -r requirements.txt
```

## Configuracion

```bash
cp .env.example .env   # en Windows: copy .env.example .env
```

Completa en `.env`:

- `DATABASE_URL`: cadena de conexion a PostgreSQL. En Supabase usar el
  **Transaction Pooler** (puerto `6543`) y agregar `?sslmode=require`.
- `GEMINI_API_KEY`: key de https://aistudio.google.com/app/apikey
- `TWILIO_AUTH_TOKEN`: token de la consola de Twilio

## Base de datos (migraciones)

```bash
alembic upgrade head
```

## Correr en local

```bash
uvicorn app.main:app --reload
```

La API queda en `http://localhost:8000` (`GET /` y `GET /healthz` responden OK).

Exponer el webhook con ngrok:

```bash
ngrok http 8000
```

En la consola de Twilio (Messaging > Sandbox Settings) configura
`https://TU-URL.ngrok-free.app/webhook` como *WHEN A MESSAGE COMES IN*.

> En local podes poner `TWILIO_VALIDATE_SIGNATURE=false` en el `.env` para
> probar sin firma. **En produccion debe quedar en `true`.**

## Tests

```bash
python -m pytest
```

## Estructura

```
app/
  config.py      # variables de entorno (fail-fast)
  database.py    # engine + sesion SQLAlchemy
  models.py      # Store, Product, StockMovement, ProcessedMessage
  bot.py         # logica de IA e inventario
  main.py        # FastAPI + webhook de Twilio
alembic/         # migraciones
tests/           # tests con pytest
```

## Seguridad

- Ninguna credencial esta en el codigo: todo se lee de variables de entorno.
- El webhook valida la firma `X-Twilio-Signature`.
- Los mensajes se registran por `MessageSid` para evitar duplicar stock cuando
  WhatsApp/Twilio reintentan la entrega.
- Cada cambio de stock genera un registro en `stock_movements` (historial).

## Roadmap (Fase 2, fuera de alcance de esta entrega)

- Migracion de Twilio a Meta Cloud API directo (ahorro ~90% en mensajeria).
- Planes y suscripciones (MercadoPago).
- Export de inventario a Excel.
- Unificacion de productos duplicados.
