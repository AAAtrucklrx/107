import sqlite3
import pytest
from tests.web.helpers import make_settings
from xiaowo_web.storage import WebStore


def test_titles_metadata_events_encrypted_and_readable(tmp_path):
    store = WebStore(make_settings(tmp_path, data_key="synthetic-data-key"))
    store.initialize()
    marker = "SYNTHETIC-PRIVATE-HISTORY"
    conversation = store.create_conversation("cas:SYNTH-A", marker)
    run = store.create_run("device-a", "local", history_owner="cas:SYNTH-A", conversation_id=conversation["conversation_id"])
    store.append_event(run.run_id, "data.table", {"title": marker})
    store.append_exchange(conversation_id=conversation["conversation_id"], owner_key="cas:SYNTH-A", run_id=run.run_id, question=marker, answer=marker, metadata={"claims": [marker]})
    assert store.list_events(run.run_id)[0]["data"]["title"] == marker
    assert store.get_conversation(conversation["conversation_id"], "cas:SYNTH-A")["messages"][1]["metadata"]["claims"] == [marker]
    assert store.list_conversations("cas:SYNTH-A")[0]["title"] == marker
    for path in tmp_path.rglob("*.db*"):
        assert marker.encode() not in path.read_bytes()


def test_history_delete_removes_active_run_and_late_callbacks(tmp_path):
    store = WebStore(make_settings(tmp_path, data_key="synthetic-data-key"))
    store.initialize()
    conv = store.create_conversation("cas:SYNTH-A", "private")
    run = store.create_run("device-a", "local", history_owner="cas:SYNTH-A", conversation_id=conv["conversation_id"])
    store.append_event(run.run_id, "answer.delta", {"delta": "private"})
    store.set_run_intent(run.run_id, "personal", question="private")
    assert store.delete_all_conversations("cas:SYNTH-A") == 1
    assert store.get_run(run.run_id) is None
    assert store.list_events(run.run_id) == []
    with pytest.raises(KeyError):
        store.append_event(run.run_id, "answer.delta", {"delta": "late"})
    with pytest.raises(KeyError):
        store.append_exchange(conversation_id=conv["conversation_id"], owner_key="cas:SYNTH-A", run_id=run.run_id, question="late", answer="late", metadata={})
    assert store.finish_run(run.run_id, "completed", "answer.completed", {}) is None


def test_history_delete_covers_multiple_devices_but_preserves_other_account(tmp_path):
    store = WebStore(make_settings(tmp_path, data_key="synthetic-data-key"))
    store.initialize()
    conv_a = store.create_conversation("cas:A", "A")
    conv_b = store.create_conversation("cas:B", "B")
    runs = [store.create_run(device, "local", history_owner=owner, conversation_id=conv["conversation_id"])
            for device, owner, conv in (("A-phone", "cas:A", conv_a), ("A-web", "cas:A", conv_a), ("B-phone", "cas:B", conv_b))]
    for run in runs:
        store.append_event(run.run_id, "answer.delta", {"delta": "private"})
    store.delete_all_conversations("cas:A")
    assert [store.get_run(run.run_id) is None for run in runs] == [True, True, False]
    assert store.list_events(runs[2].run_id)[0]["data"] == {"delta": "private"}
    assert store.get_conversation(conv_b["conversation_id"], "cas:B") is not None
