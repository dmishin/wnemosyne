"""Settings page API and card preview, through the Flask app."""
import json

import pytest

from wnem.settings import validate_scheduler, validate_tag_styles


@pytest.fixture
def client(builder, tmp_path, monkeypatch):
    f = builder.fact(f="front", b="back")
    builder.card(f, tags="lang::ja")
    builder.done().close()
    data = tmp_path / "data"
    data.mkdir()
    (data / "settings.json").write_text(json.dumps({"db_path": builder.path, "source_db": ""}))
    monkeypatch.setenv("APP_DATA_DIR", str(data))
    import app as app_module
    app_module._session = None
    yield app_module.app.test_client()
    if app_module._session is not None:
        app_module._session.db.close()
    app_module._session = None


def test_validators():
    assert validate_scheduler({"day_starts_at": 5, "randomise_new_cards": True,
                               "max_scheduled_interval_days": None}) == \
        {"day_starts_at": 5, "randomise_new_cards": True, "max_scheduled_interval_days": None}
    for bad in ({"day_starts_at": 24}, {"day_starts_at": "3"}, {"randomise_new_cards": 1},
                {"non_memorised_cards_in_hand": 0}, {"machine_id": "x"}):
        with pytest.raises(ValueError):
            validate_scheduler(bad)
    assert validate_tag_styles({" ja ": " color: red; .fk-b { color: blue } ", "x": " "}) == \
        {"ja": "color: red; .fk-b { color: blue }"}
    for bad in ({"ja": "} body { color: red"}, {"ja": "a {"}, {"ja": "</style>"}):
        with pytest.raises(ValueError):
            validate_tag_styles(bad)


def test_settings_roundtrip(client, builder):
    s = client.get("/api/settings").get_json()
    assert s["paths"]["database"].endswith("test.db")
    assert s["scheduler"]["day_starts_at"] == 3 and s["tag_styles"] == {}
    r = client.post("/api/settings", json={"scheduler": {"non_memorised_cards_in_hand": 5},
                                           "tag_styles": {"lang": "font-size: 2em;"}})
    assert r.status_code == 200
    s = client.get("/api/settings").get_json()
    assert s["scheduler"]["non_memorised_cards_in_hand"] == 5
    assert s["tag_styles"] == {"lang": "font-size: 2em;"}
    assert client.post("/api/settings", json={"scheduler": {"day_starts_at": 99}}).status_code == 400
    assert client.post("/api/settings", json={"tag_styles": {"a": "}"}}).status_code == 400


def test_add_defaults_remembered(client):
    assert client.get("/api/add_defaults").get_json() == {"card_type_id": "", "tags": ""}
    assert client.post("/api/add_defaults", json={"card_type_id": "3"}).status_code == 200
    assert client.post("/api/add_defaults", json={"card_type_id": "5"}).status_code == 400
    assert client.get("/api/add_defaults").get_json()["card_type_id"] == "3"
    r = client.post("/api/cards", json={"card_type_id": "2", "fields": {"f": "cat", "b": "Katze"},
                                        "tags": " de ,, animals ", "grade": -1})
    assert r.status_code == 200
    assert client.get("/api/add_defaults").get_json() == {"card_type_id": "2",
                                                          "tags": "de, animals"}
    # Kept in settings.json, so it survives a restart.
    import app as app_module
    app_module._session.db.close()
    app_module._session = None
    assert client.get("/api/add_defaults").get_json()["tags"] == "de, animals"


def test_preview_renders_without_saving(client):
    r = client.post("/api/preview", json={"card_type_id": "2",
                                          "fields": {"f": "dog\nhound", "b": "<b>hund</b>"}})
    views = r.get_json()
    assert [v["view"] for v in views] == ["Front-to-back", "Back-to-front"]
    assert views[0]["question"] == '<div class="fk fk-f">dog<br>hound</div>'
    assert views[1]["question"] == '<div class="fk fk-b"><b>hund</b></div>'
    assert client.get("/api/cards").get_json()["total"] == 1
    assert client.post("/api/preview", json={"card_type_id": "5"}).status_code == 400
