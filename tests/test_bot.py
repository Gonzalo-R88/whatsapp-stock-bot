"""Tests de la logica del bot."""

from sqlalchemy import text

from app import bot


def fake_text(response):
    def _inner(text_msg):  # noqa: ARG001
        return response

    return _inner


def set_text(monkeypatch, response):
    monkeypatch.setattr(bot, "analyze_text_with_gemini", fake_text(response))


def test_normalize_name():
    assert bot.normalize_name("  Coca   COLA ") == "coca cola"
    assert bot.normalize_name("Corona") == bot.normalize_name("corona")


def test_actualizar_crea_producto_y_movimiento(db, monkeypatch):
    set_text(
        monkeypatch,
        {"accion": "ACTUALIZAR", "producto": "Coca Cola", "cantidad": 5, "motivo": "entrada"},
    )
    reply = bot.handle_incoming_message(db, "+5491100", "cargue 5 cocas", message_sid="SM1")

    assert "5" in reply
    row = db.execute(
        text("SELECT stock_quantity FROM products WHERE name_normalized = 'coca cola'")
    ).fetchone()
    assert row[0] == 5

    movement = db.execute(
        text("SELECT quantity_change, movement_type FROM stock_movements")
    ).fetchone()
    assert movement[0] == 5
    assert movement[1] == "entrada"


def test_entrada_case_insensitive_no_duplica(db, monkeypatch):
    set_text(
        monkeypatch,
        {"accion": "ACTUALIZAR", "producto": "Corona", "cantidad": 3, "motivo": "entrada"},
    )
    bot.handle_incoming_message(db, "+5491101", "corona", message_sid="SM2")
    set_text(
        monkeypatch,
        {"accion": "ACTUALIZAR", "producto": "corona", "cantidad": 2, "motivo": "entrada"},
    )
    bot.handle_incoming_message(db, "+5491101", "corona", message_sid="SM3")

    count = db.execute(text("SELECT COUNT(*) FROM products")).scalar()
    total = db.execute(text("SELECT stock_quantity FROM products")).scalar()
    assert count == 1
    assert total == 5


def test_salida_no_permite_stock_negativo(db, monkeypatch):
    set_text(
        monkeypatch,
        {"accion": "ACTUALIZAR", "producto": "Termo", "cantidad": 2, "motivo": "entrada"},
    )
    bot.handle_incoming_message(db, "+5491102", "2 termos", message_sid="SM4")

    set_text(
        monkeypatch,
        {"accion": "ACTUALIZAR", "producto": "Termo", "cantidad": 10, "motivo": "salida"},
    )
    reply = bot.handle_incoming_message(db, "+5491102", "vendi 10", message_sid="SM5")

    assert "no podes" in reply.lower()
    stock = db.execute(
        text("SELECT stock_quantity FROM products WHERE name_normalized = 'termo'")
    ).scalar()
    assert stock == 2


def test_salida_producto_inexistente(db, monkeypatch):
    set_text(
        monkeypatch,
        {"accion": "ACTUALIZAR", "producto": "Fantasma", "cantidad": 1, "motivo": "salida"},
    )
    reply = bot.handle_incoming_message(db, "+5491103", "vendi fantasma", message_sid="SM6")
    assert "no existe" in reply.lower()


def test_lote_procesa_varios_productos(db, monkeypatch):
    set_text(
        monkeypatch,
        {
            "accion": "LOTE",
            "productos": [
                {"producto": "Yerba", "cantidad": 2, "motivo": "entrada"},
                {"producto": "Te", "cantidad": 4, "motivo": "entrada"},
            ],
        },
    )
    reply = bot.handle_incoming_message(db, "+5491104", "yerba 2 y te 4", message_sid="SM7")
    assert "Yerba" in reply
    assert "Te" in reply
    assert db.execute(text("SELECT COUNT(*) FROM products")).scalar() == 2


def test_consultar_inventario(db, monkeypatch):
    set_text(
        monkeypatch,
        {"accion": "ACTUALIZAR", "producto": "Vino", "cantidad": 7, "motivo": "entrada"},
    )
    bot.handle_incoming_message(db, "+5491105", "vino 7", message_sid="SM8")

    set_text(monkeypatch, {"accion": "CONSULTAR"})
    reply = bot.handle_incoming_message(db, "+5491105", "que tengo?", message_sid="SM9")
    assert "Vino" in reply
    assert "7" in reply


def test_consultar_vacio(db, monkeypatch):
    set_text(monkeypatch, {"accion": "CONSULTAR"})
    reply = bot.handle_incoming_message(db, "+5491106", "que tengo?", message_sid="SM10")
    assert "vacio" in reply.lower()


def test_consultar_producto_puntual(db, monkeypatch):
    set_text(
        monkeypatch,
        {"accion": "ACTUALIZAR", "producto": "Coca Cola", "cantidad": 7, "motivo": "entrada"},
    )
    bot.handle_incoming_message(db, "+5491140", "coca 7", message_sid="SM20")
    set_text(
        monkeypatch,
        {"accion": "ACTUALIZAR", "producto": "Cerveza", "cantidad": 3, "motivo": "entrada"},
    )
    bot.handle_incoming_message(db, "+5491140", "cerveza 3", message_sid="SM21")

    set_text(monkeypatch, {"accion": "CONSULTAR", "producto": "coca"})
    reply = bot.handle_incoming_message(db, "+5491140", "cuantas cocas tengo?", message_sid="SM22")
    assert "Coca Cola" in reply
    assert "7" in reply
    assert "Cerveza" not in reply


def test_consultar_producto_inexistente(db, monkeypatch):
    set_text(monkeypatch, {"accion": "CONSULTAR", "producto": "sprite"})
    reply = bot.handle_incoming_message(db, "+5491141", "cuantas sprite?", message_sid="SM23")
    assert "No encontre" in reply


def test_idempotencia_no_duplica_stock(db, monkeypatch):
    set_text(
        monkeypatch,
        {"accion": "ACTUALIZAR", "producto": "Mate", "cantidad": 1, "motivo": "entrada"},
    )
    first = bot.handle_incoming_message(db, "+5491107", "1 mate", message_sid="SMDUP")
    second = bot.handle_incoming_message(db, "+5491107", "1 mate", message_sid="SMDUP")

    assert first != ""
    assert second == ""
    assert db.execute(text("SELECT stock_quantity FROM products")).scalar() == 1


def test_rechazar_devuelve_motivo(db, monkeypatch):
    set_text(monkeypatch, {"accion": "RECHAZAR", "motivo": "Foto borrosa."})
    reply = bot.handle_incoming_message(db, "+5491108", "?", message_sid="SM11")
    assert "Foto borrosa." in reply


def test_saludo_responde_bienvenida(db, monkeypatch):
    set_text(monkeypatch, {"accion": "SALUDO"})
    reply = bot.handle_incoming_message(db, "+5491110", "hola", message_sid="SM13")
    assert reply == bot.MSG_SALUDO
    assert "Hola" in reply


def test_ayuda_explica_uso(db, monkeypatch):
    set_text(monkeypatch, {"accion": "AYUDA"})
    reply = bot.handle_incoming_message(db, "+5491111", "como te uso?", message_sid="SM14")
    assert reply == bot.MSG_AYUDA
    assert "inventario" in reply.lower()


def test_error_no_filtra_detalles(db, monkeypatch):
    set_text(monkeypatch, {"accion": "ERROR", "detalle": "stacktrace secreto"})
    reply = bot.handle_incoming_message(db, "+5491109", "algo", message_sid="SM12")
    assert "stacktrace" not in reply
    assert reply == bot.MSG_ERROR


def test_truncate_reply():
    largo = "x" * 5000
    result = bot.truncate_reply(largo)
    assert len(result) <= bot.settings.MAX_REPLY_CHARS
    assert "recortada" in result


def test_analyze_text_pasa_timeout(monkeypatch):
    captured = {}

    class FakeResponse:
        text = '{"accion": "SALUDO"}'

    class FakeModel:
        def generate_content(self, *args, **kwargs):
            captured.update(kwargs)
            return FakeResponse()

    monkeypatch.setattr(bot, "get_model", lambda: FakeModel())
    bot.analyze_text_with_gemini("hola")

    timeout = captured["request_options"]["timeout"]
    assert 0 < timeout <= bot.settings.GEMINI_TIMEOUT_SECONDS


def test_producto_no_string_no_rompe(db, monkeypatch):
    set_text(monkeypatch, {"accion": "ACTUALIZAR", "producto": 123, "cantidad": 1})
    reply = bot.handle_incoming_message(db, "+5491120", "algo", message_sid="SM15")
    assert "No pude identificar" in reply


def test_cantidad_se_acota(db, monkeypatch):
    set_text(
        monkeypatch,
        {"accion": "ACTUALIZAR", "producto": "Clavo", "cantidad": 10**12},
    )
    bot.handle_incoming_message(db, "+5491121", "clavos", message_sid="SM16")
    stock = db.execute(
        text("SELECT stock_quantity FROM products WHERE name_normalized = 'clavo'")
    ).scalar()
    assert stock == 1_000_000


def test_audio_se_procesa(db, monkeypatch):
    monkeypatch.setattr(
        bot,
        "analyze_audio_with_gemini",
        lambda _url, _mime: {
            "accion": "ACTUALIZAR",
            "producto": "Yerba",
            "cantidad": 2,
            "motivo": "entrada",
        },
    )
    reply = bot.handle_incoming_message(
        db,
        "+5491130",
        "",
        media_url="http://x/a.ogg",
        message_sid="SM17",
        media_type="audio/ogg",
    )
    assert "Yerba" in reply
    assert db.execute(text("SELECT COUNT(*) FROM products")).scalar() == 1


def test_imagen_se_procesa(db, monkeypatch):
    monkeypatch.setattr(
        bot,
        "analyze_image_with_gemini",
        lambda _url: {
            "accion": "ACTUALIZAR",
            "producto": "Foto",
            "cantidad": 1,
            "motivo": "entrada",
        },
    )
    reply = bot.handle_incoming_message(
        db,
        "+5491132",
        "",
        media_url="http://x/f.jpg",
        message_sid="SM19",
        media_type="image/jpeg",
    )
    assert "Foto" in reply


def test_media_no_soportada(db, monkeypatch):
    called = {"n": 0}

    def _boom(*_args, **_kwargs):
        called["n"] += 1
        return {"accion": "ACTUALIZAR", "producto": "X", "cantidad": 1}

    monkeypatch.setattr(bot, "analyze_image_with_gemini", _boom)
    monkeypatch.setattr(bot, "analyze_audio_with_gemini", _boom)
    reply = bot.handle_incoming_message(
        db,
        "+5491131",
        "",
        media_url="http://x/doc.pdf",
        message_sid="SM18",
        media_type="application/pdf",
    )
    assert reply == bot.MSG_MEDIA_NO_SOPORTADO
    assert called["n"] == 0
