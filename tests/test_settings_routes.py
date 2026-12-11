from flask import Flask

import routes.settings as settings


class FakeResult:
    def __init__(self, rows=None, row=None):
        self.rows = rows or []
        self.row = row

    def fetchall(self):
        return self.rows

    def fetchone(self):
        return self.row


class FakeConnection:
    def __init__(self, rows=None, selected_row=None):
        self.rows = rows or []
        self.selected_row = selected_row
        self.executed = []
        self.committed = False
        self.closed = False

    def execute(self, query, params=()):
        self.executed.append((query, params))
        if query.lstrip().upper().startswith("SELECT"):
            if "SELECT tiktok_username" in query:
                return FakeResult(row=self.selected_row)
            return FakeResult(rows=self.rows)
        return FakeResult()

    def commit(self):
        self.committed = True

    def close(self):
        self.closed = True


def _client():
    app = Flask(__name__)
    app.register_blueprint(settings.settings_bp)
    app.config.update(TESTING=True)
    return app.test_client()


def test_parse_id_list_normalizes_and_deduplicates_values():
    assert settings._parse_id_list(" 123, 456\n789 123 invalid -4  ") == [
        123, 456, 789
    ]
    assert settings._parse_id_list("") == []


def test_checkbox_reflects_form_presence():
    app = Flask(__name__)
    with app.test_request_context("/", method="POST", data={"enabled": "0"}):
        assert settings._checkbox("enabled") == "1"
        assert settings._checkbox("missing") == "0"


def test_save_host_priority_mode_normalizes_and_clamps_values(monkeypatch):
    saved = []
    events = []
    monkeypatch.setattr(settings, "set_setting", lambda key, value: saved.append((key, value)))
    monkeypatch.setattr(settings, "log_activity_event", lambda *args: events.append(args))

    response = _client().post(
        "/admin/settings/host-priority-mode",
        data={"non_priority_mode": " OFF ", "non_priority_slow_seconds": "12"},
    )

    assert response.status_code == 302
    assert saved == [
        ("non_priority_mode", "off"),
        ("non_priority_slow_seconds", "60"),
    ]
    assert len(events) == 1
    assert "non-priority=off" in events[0][1]


def test_save_host_priority_mode_falls_back_on_invalid_values(monkeypatch):
    saved = []
    monkeypatch.setattr(settings, "set_setting", lambda key, value: saved.append((key, value)))
    monkeypatch.setattr(settings, "log_activity_event", lambda *args: None)

    response = _client().post(
        "/admin/settings/host-priority-mode",
        data={"non_priority_mode": "unknown", "non_priority_slow_seconds": "not-a-number"},
    )

    assert response.status_code == 302
    assert saved == [
        ("non_priority_mode", "slow"),
        ("non_priority_slow_seconds", "300"),
    ]


def test_add_tier_accepts_numeric_role_and_clamps_negative_coins(monkeypatch):
    calls = []
    monkeypatch.setattr(settings, "add_role_tier", lambda *args: calls.append(args))

    response = _client().post(
        "/admin/settings/tier/add",
        data={"group_key": "permanent", "role_id": "12345", "min_coins": "-9"},
    )

    assert response.status_code == 302
    assert calls == [("permanent", "12345", 0)]
    assert "Tier+added" in response.headers["Location"]


def test_add_tier_rejects_non_numeric_role_id(monkeypatch):
    calls = []
    monkeypatch.setattr(settings, "add_role_tier", lambda *args: calls.append(args))

    response = _client().post(
        "/admin/settings/tier/add",
        data={"role_id": "role-123", "min_coins": "not-a-number"},
    )

    assert response.status_code == 302
    assert calls == []
    assert "Invalid+role+ID" in response.headers["Location"]


def test_remove_tier_delegates_to_database_helper(monkeypatch):
    deleted = []
    monkeypatch.setattr(settings, "delete_role_tier", deleted.append)

    response = _client().post("/admin/settings/tier/delete/42")

    assert response.status_code == 302
    assert deleted == [42]


def test_alias_routes_delegate_form_values(monkeypatch):
    added = []
    deleted = []
    monkeypatch.setattr(settings, "add_host_alias", lambda *args: added.append(args))
    monkeypatch.setattr(settings, "delete_host_alias", deleted.append)

    client = _client()
    add_response = client.post(
        "/admin/settings/alias/add",
        data={"alias": "mommy", "host_name": "Sinta"},
    )
    delete_response = client.post(
        "/admin/settings/alias/delete",
        data={"alias": "mommy"},
    )

    assert add_response.status_code == 302
    assert delete_response.status_code == 302
    assert added == [("mommy", "Sinta")]
    assert deleted == ["mommy"]


def test_save_hosts_batch_updates_and_deletes_only_changed_rows(monkeypatch):
    conn = FakeConnection(rows=[
        (1, "alice", 1, 1),
        (2, "bob", 0, 1),
        (3, "charlie", 1, 0),
    ])
    events = []
    monkeypatch.setattr(settings, "get_db_connection", lambda: conn)
    monkeypatch.setattr(settings, "log_activity_event", lambda *args: events.append(args))

    response = _client().post(
        "/admin/settings/hosts/save",
        data={
            "active_1": "1",
            "priority_1": "1",
            "active_2": "1",
            "priority_2": "1",
            "delete_3": "1",
        },
    )

    writes = [(query, params) for query, params in conn.executed
              if query.lstrip().upper().startswith(("UPDATE", "DELETE"))]
    assert response.status_code == 302
    assert writes == [
        ("UPDATE hosts SET is_active = ?, is_priority = ? WHERE host_id = ?", (1, 1, 2)),
        ("DELETE FROM hosts WHERE host_id = ?", (3,)),
    ]
    assert conn.committed is True
    assert conn.closed is True
    assert "changed=2, deleted=1" in events[0][1]


def test_toggle_host_priority_flips_existing_value(monkeypatch):
    conn = FakeConnection(selected_row=("Alice", 1))
    events = []
    monkeypatch.setattr(settings, "get_db_connection", lambda: conn)
    monkeypatch.setattr(settings, "log_activity_event", lambda *args: events.append(args))

    response = _client().post("/admin/toggle-host-priority/7")

    assert response.status_code == 302
    assert conn.executed[-1] == (
        "UPDATE hosts SET is_priority = ? WHERE host_id = ?", (0, 7)
    )
    assert conn.committed is True
    assert conn.closed is True
    assert events[0][2] == "alice"


def test_toggle_host_priority_handles_missing_host(monkeypatch):
    conn = FakeConnection(selected_row=None)
    events = []
    monkeypatch.setattr(settings, "get_db_connection", lambda: conn)
    monkeypatch.setattr(settings, "log_activity_event", lambda *args: events.append(args))

    response = _client().post("/admin/toggle-host-priority/999")

    assert response.status_code == 302
    assert conn.committed is False
    assert conn.closed is True
    assert events == []


def test_update_tier_saves_coins_and_triggers_reconcile(monkeypatch):
    updated = []
    events = []
    refreshed = []
    monkeypatch.setattr(
        settings, "update_role_tier",
        lambda tier_id, **kwargs: updated.append((tier_id, kwargs)) or True,
    )
    monkeypatch.setattr(settings, "log_activity_event", lambda *args: events.append(args))
    monkeypatch.setattr(settings, "set_tier_refresh_handler", lambda handler: None)
    monkeypatch.setattr(settings, "_tier_refresh_handler", lambda: refreshed.append(True))

    response = _client().post(
        "/admin/settings/tier/update/7",
        data={"min_coins": "2500"},
    )

    assert response.status_code == 302
    assert updated == [(7, {"min_coins": 2500})]
    assert refreshed == [True]
    assert events and "2500" in events[0][1]
    assert "syncing" in response.headers["Location"]


def test_update_tier_clamps_negative_coins(monkeypatch):
    updated = []
    monkeypatch.setattr(
        settings, "update_role_tier",
        lambda tier_id, **kwargs: updated.append((tier_id, kwargs)) or True,
    )
    monkeypatch.setattr(settings, "log_activity_event", lambda *args: None)
    monkeypatch.setattr(settings, "_tier_refresh_handler", None)

    response = _client().post(
        "/admin/settings/tier/update/9",
        data={"min_coins": "-100"},
    )

    assert response.status_code == 302
    assert updated == [(9, {"min_coins": 0})]


def test_update_tier_edits_role_id_and_coins(monkeypatch):
    updated = []
    refreshed = []
    monkeypatch.setattr(
        settings, "update_role_tier",
        lambda tier_id, **kwargs: updated.append((tier_id, kwargs)) or True,
    )
    monkeypatch.setattr(settings, "log_activity_event", lambda *args: None)
    monkeypatch.setattr(settings, "_tier_refresh_handler", lambda: refreshed.append(True))

    response = _client().post(
        "/admin/settings/tier/update/7",
        data={"role_id": "987654321098765432", "min_coins": "2500"},
    )

    assert response.status_code == 302
    assert updated == [
        (7, {"min_coins": 2500, "role_id": "987654321098765432"})
    ]
    assert refreshed == [True]
    assert "Tier+updated" in response.headers["Location"]


def test_update_tier_rejects_invalid_role_id_without_updating(monkeypatch):
    updated = []
    refreshed = []
    monkeypatch.setattr(
        settings, "update_role_tier",
        lambda tier_id, **kwargs: updated.append((tier_id, kwargs)) or True,
    )
    monkeypatch.setattr(settings, "log_activity_event", lambda *args: None)
    monkeypatch.setattr(settings, "_tier_refresh_handler", lambda: refreshed.append(True))

    response = _client().post(
        "/admin/settings/tier/update/7",
        data={"role_id": "not-a-role", "min_coins": "2500"},
    )

    assert response.status_code == 302
    assert updated == []
    assert refreshed == []
    assert "Invalid+role+ID" in response.headers["Location"]


def test_update_tier_reports_missing_tier(monkeypatch):
    updated = []
    events = []
    refreshed = []
    monkeypatch.setattr(
        settings, "update_role_tier",
        lambda tier_id, **kwargs: updated.append((tier_id, kwargs)) or False,
    )
    monkeypatch.setattr(settings, "log_activity_event", lambda *args: events.append(args))
    monkeypatch.setattr(settings, "_tier_refresh_handler", lambda: refreshed.append(True))

    response = _client().post(
        "/admin/settings/tier/update/404",
        data={"role_id": "123", "min_coins": "100"},
    )

    assert response.status_code == 302
    assert updated == [(404, {"min_coins": 100, "role_id": "123"})]
    assert events == []
    assert refreshed == []
    assert "Tier+not+found" in response.headers["Location"]


def test_update_tier_rejects_non_numeric_coins(monkeypatch):
    updated = []
    monkeypatch.setattr(
        settings, "update_role_tier", lambda tier_id, **kwargs: updated.append((tier_id, kwargs))
    )

    response = _client().post(
        "/admin/settings/tier/update/9",
        data={"min_coins": "not-a-number"},
    )

    assert response.status_code == 302
    assert updated == []
    assert "Invalid+minimum+coins" in response.headers["Location"]


def _patch_save_settings(monkeypatch):
    saved = {}
    monkeypatch.setattr(settings, "set_setting", lambda key, value: saved.__setitem__(key, value))
    monkeypatch.setattr(settings, "get_setting", lambda key, default="": default)
    monkeypatch.setattr(settings, "get_bool_setting", lambda key, default=False: default)
    monkeypatch.setattr(settings, "_verification_refresh_handler", None)
    monkeypatch.setattr(settings, "_presence_refresh_handler", None)
    return saved


def test_save_settings_stores_multiple_verified_and_admin_role_ids(monkeypatch):
    saved = _patch_save_settings(monkeypatch)

    response = _client().post(
        "/admin/settings/save",
        data={
            "master_enabled": "1",
            "verified_role_ids": "111\n222, 333\n111",
            "admin_role_ids": "444 555",
        },
    )

    assert response.status_code == 302
    assert saved["verified_role_ids"] == "[111, 222, 333]"
    assert saved["admin_role_ids"] == "[444, 555]"
    # Legacy single-ID keys stay in sync for older code paths.
    assert saved["verified_role_id"] == "111"
    assert saved["admin_role_id"] == "444"


def test_save_settings_accepts_legacy_single_role_fields(monkeypatch):
    saved = _patch_save_settings(monkeypatch)

    response = _client().post(
        "/admin/settings/save",
        data={
            "master_enabled": "1",
            "verified_role_id": "123",
            "admin_role_id": "456",
        },
    )

    assert response.status_code == 302
    assert saved["verified_role_ids"] == "[123]"
    assert saved["admin_role_ids"] == "[456]"


def test_save_settings_clamps_max_concurrent_connections(monkeypatch):
    saved = _patch_save_settings(monkeypatch)

    response = _client().post(
        "/admin/settings/save",
        data={"master_enabled": "1", "max_concurrent_observer_connections": "99"},
    )

    assert response.status_code == 302
    assert saved["max_concurrent_observer_connections"] == "20"


def test_save_settings_falls_back_to_two_slots_on_invalid_value(monkeypatch):
    saved = _patch_save_settings(monkeypatch)

    response = _client().post(
        "/admin/settings/save",
        data={"master_enabled": "1", "max_concurrent_observer_connections": "abc"},
    )

    assert response.status_code == 302
    assert saved["max_concurrent_observer_connections"] == "2"


def test_settings_page_has_sticky_save_bar_and_dirty_state(monkeypatch):
    monkeypatch.setattr(settings, "get_bool_setting", lambda key, default=False: default)
    monkeypatch.setattr(settings, "get_setting", lambda key, default="": default)
    monkeypatch.setattr(settings, "get_int_list_setting", lambda key: [])
    monkeypatch.setattr(settings, "get_announcement_channel_ids", lambda: [])
    monkeypatch.setattr(settings, "get_json_list_setting", lambda key: [])
    monkeypatch.setattr(settings, "get_all_hosts", lambda: [])
    monkeypatch.setattr(settings, "get_host_aliases", lambda: [])
    monkeypatch.setattr(settings, "get_role_tiers", lambda group=None: [])
    monkeypatch.setattr(
        settings,
        "get_tier_settings",
        lambda: {
            "mode": "replace",
            "enabled": True,
            "permanent_enabled": False,
            "reset_enabled": False,
            "announce": False,
            "reset_interval": 4,
            "reset_unit": "weeks",
            "announce_channel_id": "",
            "last_reset": "-",
        },
    )

    app = Flask(__name__)
    app.register_blueprint(settings.settings_bp)
    app.config.update(TESTING=True)
    app.jinja_env.globals["csrf_token"] = lambda: "test-token"

    body = app.test_client().get("/admin/settings").get_data(as_text=True)

    assert 'id="bot-settings-form"' in body
    assert 'id="settings-save-bar"' in body
    assert 'id="settings-save-btn"' in body
    assert "Unsaved changes" in body
