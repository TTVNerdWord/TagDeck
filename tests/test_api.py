from __future__ import annotations

import inspect

from tagdeck import api as api_module
from tagdeck.api import Api
from tagdeck.service import TagDeckService


def test_api_exposes_bridge_methods_and_no_public_state(tmp_path, make_config):
    config = make_config()
    api = Api(TagDeckService(config, tmp_path / "data"))
    public = [name for name in dir(api) if not name.startswith("_")]
    assert all(inspect.ismethod(getattr(api, name)) for name in public)
    expected = {
        "bootstrap",
        "preview",
        "apply",
        "manual_match",
        "set_title_variant",
        "set_row_overrides",
        "search_tracker",
        "search_artists",
        "choose_folder",
        "choose_csv",
        "choose_cover",
        "cover_preview",
        "open_config",
        "reload_config",
        "update_settings",
        "set_theme",
        "convert_all",
        "delete_conversion_originals",
        "zip_preview",
        "taildrop_targets",
        "send_zip",
        "open_folder",
        "open_external",
    }
    assert expected <= set(public)
    # pywebview recursively serialises public attributes; internal services and
    # the native window must stay private.
    assert "service" not in public and "window" not in public
    assert not any(hasattr(api, name) for name in ("service", "window"))


def test_api_reports_theme_errors_as_data(tmp_path, make_config):
    api = Api(TagDeckService(make_config(), tmp_path / "data"))
    assert api.set_theme("sepia")["ok"] is False
    assert api.set_theme("dark") == {"ok": True, "theme": "dark"}


def test_api_accepts_a_typed_album_template(tmp_path, make_config):
    api = Api(TagDeckService(make_config(), tmp_path / "data"))
    result = api.update_settings({"album_template": "{year} Sessions"})
    assert result["ok"] is True
    assert result["meta"]["album_template"] == "{year} Sessions"
    assert result["meta"]["album_mode"] == "custom"


def test_api_opens_only_project_community_urls(tmp_path, make_config, monkeypatch):
    api = Api(TagDeckService(make_config(), tmp_path / "data"))
    opened = []
    monkeypatch.setattr(api_module.webbrowser, "open", lambda url, new=0: opened.append(url) or True)
    report = api_module.PROJECT_GITHUB_URL + "/issues/new?template=tracker_support.yml"
    assert api.open_external(report) == {"ok": True}
    assert api.open_external(api_module.PROJECT_WEB_URL) == {"ok": True}
    assert opened == [report, api_module.PROJECT_WEB_URL]
    assert api.open_external("https://example.test/not-tagdeck")["ok"] is False
