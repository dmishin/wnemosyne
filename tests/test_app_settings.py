"""Settings page API and card preview, through the Flask app."""
import json
import os

import pytest

from wnem.settings import Settings, validate_scheduler, validate_search_engines, validate_tag_styles


@pytest.fixture
def client(builder, tmp_path):
    f = builder.fact(f="front", b="back")
    builder.card(f, tags="lang::ja")
    builder.done().close()
    data = tmp_path / "data"
    data.mkdir()
    (data / "settings.json").write_text(json.dumps({"db_path": str(builder.path)}))
    import app as app_module
    app_module.S = app_module.Session(Settings(str(data)))
    yield app_module.app.test_client()
    app_module.S.db.close()
    app_module.S = None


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


def test_validate_search_engines():
    assert validate_search_engines([
        {"name": " G ", "url": " https://g.com/?q=%s ", "tags": [" ja ", "__UNTAGGED__", "", "ja"]},
        {"name": "W", "url": "http://w.org/%s", "tags": "a, b::c"},
        {"name": "X", "url": "https://x/%s"}]) == [
        {"name": "G", "url": "https://g.com/?q=%s", "tags": ["ja"]},
        {"name": "W", "url": "http://w.org/%s", "tags": ["a", "b::c"]},
        {"name": "X", "url": "https://x/%s", "tags": []}]
    for bad in ({}, ["x"], [{"name": "", "url": "https://x/%s"}],
                [{"name": "a", "url": "https://x/"}], [{"name": "a", "url": "javascript:%s"}],
                [{"name": "a", "url": "https://x/%s", "tags": 3}]):
        with pytest.raises(ValueError):
            validate_search_engines(bad)


def test_search_engines_roundtrip(client):
    engines = client.get("/api/settings").get_json()["search_engines"]
    assert engines[0]["name"] == "Google" and any("日本語" in e["tags"] for e in engines)
    new = [{"name": "Jisho", "url": "https://jisho.org/search/%s", "tags": ["lang::ja"]}]
    assert client.post("/api/settings", json={"search_engines": new}).status_code == 200
    assert client.get("/api/settings").get_json()["search_engines"] == new
    assert client.post("/api/settings", json={"search_engines": []}).get_json()["search_engines"] == []
    assert client.post("/api/settings", json={"search_engines": [{"name": "a", "url": "x"}]}) \
        .status_code == 400


def test_settings_roundtrip(client, builder):
    s = client.get("/api/settings").get_json()
    assert s["scheduler"]["day_starts_at"] == 3 and s["tag_styles"] == {}
    r = client.post("/api/settings", json={"scheduler": {"non_memorised_cards_in_hand": 5},
                                           "tag_styles": {"lang": "font-size: 2em;"}})
    assert r.status_code == 200
    s = client.get("/api/settings").get_json()
    assert s["scheduler"]["non_memorised_cards_in_hand"] == 5
    assert s["tag_styles"] == {"lang": "font-size: 2em;"}
    assert client.post("/api/settings", json={"scheduler": {"day_starts_at": 99}}).status_code == 400
    assert client.post("/api/settings", json={"tag_styles": {"a": "}"}}).status_code == 400


def test_preview_renders_without_saving(client):
    r = client.post("/api/preview", json={"card_type_id": "2",
                                          "fields": {"f": "dog\nhound", "b": "<b>hund</b>"}})
    views = r.get_json()
    assert [v["view"] for v in views] == ["Front-to-back", "Back-to-front"]
    assert views[0]["question"] == '<div class="fk fk-f">dog<br>hound</div>'
    assert views[1]["question"] == '<div class="fk fk-b"><b>hund</b></div>'
    assert client.get("/api/cards").get_json()["total"] == 1
    assert client.post("/api/preview", json={"card_type_id": "5"}).status_code == 400


def test_second_start_is_refused(tmp_path):
    import app as app_module
    first = app_module.lock_instance(str(tmp_path))
    assert first is not None and app_module.lock_instance(str(tmp_path)) is None
    first.close()
    assert app_module.lock_instance(str(tmp_path)) is not None


def test_other_sites_are_refused(client):
    assert client.get("/api/settings", headers={"Host": "evil.example:80"}).status_code == 403
    assert client.post("/api/review/show", json={},
                       headers={"Origin": "https://evil.example"}).status_code == 403
    assert client.post("/api/review/show", json={},
                       headers={"Origin": "http://localhost"}).status_code == 200


def test_prefs_are_kept_in_settings_json(client, tmp_path):
    import app as app_module
    assert "const v = {};" in client.get("/prefs.js").get_data(as_text=True)
    client.post("/api/prefs", json={"wnem-theme": "dark", "x": "</script>"})
    js = client.get("/prefs.js").get_data(as_text=True)
    assert '"wnem-theme": "dark"' in js and "</script>" not in js
    client.post("/api/prefs", json={"x": None})
    saved = json.loads((tmp_path / "data" / "settings.json").read_text("utf-8"))
    assert saved["ui"] == {"wnem-theme": "dark"} and app_module.S.settings["ui"] == saved["ui"]
    assert client.post("/api/prefs", json={}, headers={"Origin": "http://evil.example"}).status_code == 403


def test_data_select_move_import(client, builder, tmp_path):
    import app as app_module
    from wnem import location
    d = client.get("/api/data").get_json()
    assert d["database"].endswith("test.db") and d["database_exists"]
    assert d["media"] == d["database"] + "_media"
    old = d["database"]
    # Select an empty folder: a new empty database there, and the app works on it.
    d = client.post("/api/data/select", json={"path": str(tmp_path / "new")}).get_json()
    assert d["database"] == str(tmp_path / "new" / "mnemosyne.db")
    assert d["database_exists"] and d["media_exists"]
    assert client.get("/api/cards").get_json()["total"] == 0
    assert app_module.S.settings["db_path"] == d["database"]
    # Import the first database: it has no cards here, so no question.
    assert client.post("/api/data/import", json={"path": old}).status_code == 200
    assert client.get("/api/cards").get_json()["total"] == 1
    # Importing over cards asks first.
    r = client.post("/api/data/import", json={"path": old})
    assert r.status_code == 409 and r.get_json()["cards"] == 1
    assert client.post("/api/data/import", json={"path": old, "force": True}).status_code == 200
    assert os.path.exists(d["database"] + ".bak")
    # Move it; a taken folder is refused and the app goes on where it was.
    d = client.post("/api/data/move", json={"path": str(tmp_path / "moved")}).get_json()
    assert d["database"] == str(tmp_path / "moved" / "mnemosyne.db")
    assert not os.path.exists(tmp_path / "new" / "mnemosyne.db")
    assert client.get("/api/cards").get_json()["total"] == 1
    location.create_empty(str(tmp_path / "taken" / "mnemosyne.db"))
    assert client.post("/api/data/move", json={"path": str(tmp_path / "taken")}).status_code == 400
    assert client.get("/api/data").get_json()["database"] == d["database"]
    assert client.get("/api/cards").get_json()["total"] == 1
    # Not a Mnemosyne database.
    (tmp_path / "junk.db").write_bytes(b"junk")
    assert client.post("/api/data/import", json={"path": str(tmp_path / "junk.db"),
                                                 "force": True}).status_code == 400
