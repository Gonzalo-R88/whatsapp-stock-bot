"""Tests del webhook FastAPI."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import bot
from app.database import Base, get_db
from app.main import app


@pytest.fixture()
def client():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        future=True,
    )
    Base.metadata.create_all(engine)
    testing_session = sessionmaker(bind=engine, autocommit=False, autoflush=False)

    def override_get_db():
        db = testing_session()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()
    Base.metadata.drop_all(engine)


def test_health(client):
    response = client.get("/healthz")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_webhook_responde_twiml(client, monkeypatch):
    monkeypatch.setattr(
        bot,
        "analyze_text_with_gemini",
        lambda _msg: {
            "accion": "ACTUALIZAR",
            "producto": "Agua",
            "cantidad": 3,
            "motivo": "entrada",
        },
    )
    response = client.post(
        "/webhook",
        data={
            "From": "whatsapp:+5491100000000",
            "Body": "3 aguas",
            "NumMedia": "0",
            "MessageSid": "SMTEST1",
        },
    )
    assert response.status_code == 200
    assert "<Message>" in response.text
    assert "Agua" in response.text


def test_webhook_duplicado_no_responde(client, monkeypatch):
    monkeypatch.setattr(
        bot,
        "analyze_text_with_gemini",
        lambda _msg: {"accion": "CONSULTAR"},
    )
    payload = {
        "From": "whatsapp:+5491100000001",
        "Body": "que tengo?",
        "NumMedia": "0",
        "MessageSid": "SMTESTDUP",
    }
    first = client.post("/webhook", data=payload)
    second = client.post("/webhook", data=payload)
    assert first.status_code == 200
    assert second.status_code == 200
    assert "<Message>" not in second.text
