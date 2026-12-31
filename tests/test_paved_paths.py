"""Paved Paths: dirt paths emerge from use, then get paved."""
import pathlib

from kevoroom.paved_paths import (
    add_manual, clear_all, create_state, dismiss, export_data, import_data,
    pave, paved_list, record_use, set_recording, suggestions,
    synthetic_proof)

NOW = 1767225600000
DAY = 86400000


def test_dirt_path_emerges_only_after_repeated_recent_use():
    s = create_state()
    record_use(s, "open-room", "Open room", NOW - DAY, 4)
    record_use(s, "open-room", "Open room", NOW, 4)
    assert suggestions(s, NOW) == []
    record_use(s, "open-room", "Open room", NOW, 4)
    assert [e["id"] for e in suggestions(s, NOW)] == ["open-room"]
    old = create_state()
    for _ in range(5):
        record_use(old, "old-view", "Old view", NOW - 40 * DAY)
    assert suggestions(old, NOW) == []


def test_unsafe_never_recorded_or_paved():
    s = create_state()
    for path_id, label in [("delete-room", "Delete"), ("send-mail", "Send"),
                           ("pay-now", "Pay"), ("room-x", "Delete all"),
                           ("bad id!", "Fine")]:
        assert record_use(s, path_id, label, NOW)["recorded"] is False
        assert add_manual(s, path_id, label)["ok"] is False
    assert "delete-room" not in s["paths"]


def test_dismiss_until_doubling_and_post_pave_savings_only():
    s = create_state()
    for _ in range(3):
        record_use(s, "open-room", "Open room", NOW, 4)
    dismiss(s, "open-room")
    assert suggestions(s, NOW) == []
    for _ in range(3):
        record_use(s, "open-room", "Open room", NOW, 4)
    assert [e["id"] for e in suggestions(s, NOW)] == ["open-room"]
    assert pave(s, "open-room") is True
    assert paved_list(s, NOW)[0]["steps_saved_estimate"] == 0
    record_use(s, "open-room", "Open room", NOW, 4)
    assert paved_list(s, NOW)[0]["steps_saved_estimate"] == 3
    assert paved_list(s, NOW)[0]["manual"] is False


def test_manual_labelled_recording_off_clear_stale():
    s = create_state()
    assert add_manual(s, "settings", "Settings")["ok"] is True
    assert paved_list(s, NOW)[0]["manual"] is True
    set_recording(s, False)
    assert record_use(s, "settings", "Settings", NOW)["recorded"] is False
    clear_all(s)
    assert paved_list(s, NOW) == []
    st = create_state()
    for _ in range(3):
        record_use(st, "library", "Library", NOW - 40 * DAY)
    pave(st, "library")
    assert paved_list(st, NOW)[0]["stale"] is True
    assert len(paved_list(st, NOW)) == 1  # flagged, never auto-removed


def test_export_import_and_hostile_imports():
    st = create_state()
    for _ in range(3):
        record_use(st, "library", "Library", NOW)
    pave(st, "library")
    st2 = create_state()
    assert import_data(st2, export_data(st))["ok"] is True
    assert [e["id"] for e in paved_list(st2, NOW)] == ["library"]
    assert import_data(st2, "not json")["ok"] is False
    assert import_data(st2, '{"kind":"other"}')["ok"] is False
    browser = ('{"kind":"paved-paths","state":{"recording":true,"paths":'
               '{"delete-x":{"label":"Delete","paved":true}}}}')
    import_data(st2, browser)
    assert paved_list(st2, NOW) == []  # unsafe imported path dropped


def test_synthetic_proof_and_tracker_free_static():
    proof = synthetic_proof()
    assert proof["suggestions"] == ["open-room"]
    assert proof["paved"] == ["open-room"]
    assert proof["unsafe_recorded"] is False
    assert proof["steps_saved_estimate"] == 6
    static = pathlib.Path(__file__).parent.parent / "kevoroom" / "static" \
        / "paved-paths.js"
    src = static.read_text(encoding="utf-8")
    for needle in ("fetch(", "XMLHttpRequest", "sendBeacon", "WebSocket"):
        assert needle not in src, needle
