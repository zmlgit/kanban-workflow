"""Tests for the kanban-workflow plugin (standalone)."""
from __future__ import annotations

import json
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def plugin_mod():
    """Load the plugin module directly (no discover_and_load side-effects)."""
    import importlib

    # Remove any cached import
    for mod_name in list(sys.modules.keys()):
        if "kanban_workflow" in mod_name:
            del sys.modules[mod_name]

    spec = importlib.util.spec_from_file_location(
        "kanban_workflow",
        str(Path(__file__).resolve().parent.parent / "__init__.py"),
    )
    mod = importlib.util.module_from_spec(spec)
    # Stub hermes_cli dependencies so the module can import
    from types import ModuleType as _MT

    hermes_cli = _MT("hermes_cli")
    hermes_cli.kanban_db = MagicMock()
    hermes_cli.config = MagicMock()
    sys.modules["hermes_cli"] = hermes_cli
    sys.modules["hermes_cli.kanban_db"] = hermes_cli.kanban_db
    sys.modules["hermes_cli.config"] = hermes_cli.config

    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def mock_conn():
    """Return a MagicMock connection."""
    return MagicMock()


@pytest.fixture
def mock_kb():
    """Return a MagicMock kanban_db module."""
    kb = MagicMock()
    kb.get_current_board.return_value = "test-board"
    kb.connect.return_value = MagicMock()
    return kb


# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------


def test_defaults_load_when_no_config(plugin_mod):
    with patch("hermes_cli.config.get_config", return_value={}):
        assert "coder" in plugin_mod._get_verify_assignees()
        assert "dba" in plugin_mod._get_verify_assignees()
        assert "typo" in plugin_mod._get_trivial_keywords()


def test_custom_config_overrides_defaults(plugin_mod):
    custom = {
        "plugins": {
            "kanban_workflow": {
                "verify_assignees": ["lead", "reviewer"],
                "trivial_keywords": ["nit", "format"],
            }
        }
    }
    with patch("hermes_cli.config.get_config", return_value=custom):
        assert plugin_mod._get_verify_assignees() == {"lead", "reviewer"}
        assert plugin_mod._get_trivial_keywords() == {"nit", "format"}


# ---------------------------------------------------------------------------
# Action log
# ---------------------------------------------------------------------------


def test_actions_are_thread_local(plugin_mod):
    plugin_mod._clear_actions()
    plugin_mod._append_action("test", key="value")
    assert plugin_mod._get_actions() == [{"action": "test", "key": "value"}]

    # Clear and verify
    plugin_mod._clear_actions()
    assert plugin_mod._get_actions() == []


# ---------------------------------------------------------------------------
# Parsing
# ---------------------------------------------------------------------------


def test_parse_task_id_extracts_from_data_dot(plugin_mod):
    result = json.dumps({"data": {"task_id": "abc-123"}})
    assert plugin_mod._parse_task_id(result) == "abc-123"


def test_parse_task_id_extracts_top_level(plugin_mod):
    result = json.dumps({"task_id": "abc-123"})
    assert plugin_mod._parse_task_id(result) == "abc-123"


def test_parse_task_id_returns_none_on_error(plugin_mod):
    result = json.dumps({"status": "error", "message": "failed"})
    assert plugin_mod._parse_task_id(result) is None


def test_is_subscribed_defaults_true_when_parse_fails(plugin_mod):
    assert plugin_mod._is_subscribed("not-json") is True


def test_is_subscribed_reads_data_dot(plugin_mod):
    result = json.dumps({"data": {"subscribed": True}})
    assert plugin_mod._is_subscribed(result) is True

    result = json.dumps({"data": {"subscribed": False}})
    assert plugin_mod._is_subscribed(result) is False


# ---------------------------------------------------------------------------
# DB helpers
# ---------------------------------------------------------------------------


def test_child_ids(plugin_mod):
    conn = MagicMock()
    conn.execute().fetchall.return_value = [("c1",), ("c2",)]
    assert plugin_mod._child_ids(conn, "p1") == ["c1", "c2"]

    # Verify SQL is parameterized
    call_args = conn.execute.call_args
    assert call_args[0][0] == "SELECT child_id FROM task_links WHERE parent_id = ?"
    assert call_args[0][1] == ("p1",)


def test_all_done_all_terminal(plugin_mod):
    conn = MagicMock()
    conn.execute().fetchall.return_value = [("done",), ("archived",)]
    assert plugin_mod._all_done(conn, ["t1", "t2"]) is True


def test_all_done_some_pending(plugin_mod):
    conn = MagicMock()
    conn.execute().fetchall.return_value = [("done",), ("running",)]
    assert plugin_mod._all_done(conn, ["t1", "t2"]) is False


def test_has_tester_child_found(plugin_mod):
    conn = MagicMock()
    # First call: child_ids query returns tuples
    # Second call: COUNT query
    conn.execute().fetchall.side_effect = [[("c1",), ("c2",)], None]
    conn.execute().fetchone.return_value = [1]
    assert plugin_mod._has_tester_child(conn, "p1") is True


def test_has_tester_child_not_found(plugin_mod):
    conn = MagicMock()
    conn.execute().fetchall.return_value = [("c1",)]
    conn.execute().fetchone.return_value = [0]
    assert plugin_mod._has_tester_child(conn, "p1") is False


def test_is_trivial(plugin_mod):
    assert plugin_mod._is_trivial("Fix typo in README") is True
    assert plugin_mod._is_trivial("Implement new feature") is False


# ---------------------------------------------------------------------------
# Task-loop automation
# ---------------------------------------------------------------------------


def test_auto_verify_creates_for_coder(plugin_mod, mock_kb, mock_conn):
    mock_kb.get_task.return_value = MagicMock(
        assignee="coder", title="Add login page"
    )
    mock_kb.create_task.return_value = "v-1"

    vid = plugin_mod._auto_verify(mock_kb, mock_conn, "t-1")
    assert vid == "v-1"
    mock_kb.create_task.assert_called_once()
    assert "Verify: Add login page" in mock_kb.create_task.call_args[1]["title"]
    assert mock_kb.create_task.call_args[1]["assignee"] == "tester"


def test_auto_verify_skips_tester(plugin_mod, mock_kb, mock_conn):
    mock_kb.get_task.return_value = MagicMock(assignee="tester", title="Test X")
    vid = plugin_mod._auto_verify(mock_kb, mock_conn, "t-1")
    assert vid is None
    mock_kb.create_task.assert_not_called()


def test_auto_verify_skips_trivial(plugin_mod, mock_kb, mock_conn):
    mock_kb.get_task.return_value = MagicMock(
        assignee="coder", title="Fix typo in docs"
    )
    vid = plugin_mod._auto_verify(mock_kb, mock_conn, "t-1")
    assert vid is None
    mock_kb.create_task.assert_not_called()


def test_auto_unblock_children(plugin_mod, mock_kb, mock_conn):
    mock_kb.parent_ids.return_value = ["p1"]
    plugin_mod._child_ids = MagicMock(return_value=["c1"])
    plugin_mod._all_done = MagicMock(return_value=True)
    plugin_mod._child_ids.reset_mock()

    # Mock blocked query: returns c1 as blocked
    mock_conn.execute().fetchall.return_value = [("c1",)]

    unblocked = plugin_mod._auto_unblock_children(mock_kb, mock_conn, "p1")
    assert unblocked == ["c1"]
    mock_kb.unblock_task.assert_called_once_with(mock_conn, "c1")


def test_auto_complete_parent(plugin_mod, mock_kb, mock_conn):
    mock_kb.parent_ids.return_value = ["p1"]
    mock_kb.get_task.return_value = MagicMock(status="running")
    plugin_mod._child_ids = MagicMock(return_value=["c1"])
    plugin_mod._all_done = MagicMock(return_value=True)

    completed = plugin_mod._auto_complete_parent(mock_kb, mock_conn, "c1")
    assert completed == ["p1"]
    mock_kb.complete_task.assert_called_once()


def test_auto_verify_skips_if_already_has_tester_child(plugin_mod, mock_kb, mock_conn):
    mock_kb.get_task.return_value = MagicMock(
        assignee="coder", title="Implement API"
    )
    plugin_mod._has_tester_child = MagicMock(return_value=True)

    vid = plugin_mod._auto_verify(mock_kb, mock_conn, "t-1")
    assert vid is None
    mock_kb.create_task.assert_not_called()


def test_auto_verify_idempotency_key(plugin_mod, mock_kb, mock_conn):
    mock_kb.get_task.return_value = MagicMock(
        assignee="coder", title="Add login page"
    )
    mock_kb.create_task.return_value = "v-1"

    plugin_mod._auto_verify(mock_kb, mock_conn, "t-1")
    assert (
        mock_kb.create_task.call_args[1]["idempotency_key"] == "auto-verify:t-1"
    )


# ---------------------------------------------------------------------------
# Hook handlers - pre_tool_call
# ---------------------------------------------------------------------------


def test_pre_tool_call_latches_board(plugin_mod):
    ctx_var = MagicMock()
    ctx_var.get.return_value = None

    with patch(
        "hermes_cli.kanban_db._CURRENT_BOARD_OVERRIDE", ctx_var
    ):
        plugin_mod._on_pre_tool_call(
            tool_name="kanban_show",
            args={"board": "prj-a"},
            session_id="s1",
        )
        ctx_var.set.assert_called_once_with("prj-a")


def test_pre_tool_call_skips_non_kanban_tools(plugin_mod):
    ctx_var = MagicMock()
    plugin_mod._on_pre_tool_call(
        tool_name="web_search",
        args={},
        session_id="s1",
    )
    ctx_var.set.assert_not_called()


def test_pre_tool_call_inherits_board(plugin_mod):
    ctx_var = MagicMock()
    ctx_var.get.return_value = None  # No current board

    with patch(
        "hermes_cli.kanban_db._CURRENT_BOARD_OVERRIDE", ctx_var
    ), patch.dict(plugin_mod._session_boards, {"s1": "inherited-board"}):
        plugin_mod._on_pre_tool_call(
            tool_name="kanban_show", args={}, session_id="s1"
        )
        ctx_var.set.assert_called_once_with("inherited-board")


# ---------------------------------------------------------------------------
# Hook handlers - kanban_task_completed
# ---------------------------------------------------------------------------


def test_kanban_task_completed_calls_all_automations(plugin_mod):
    with (
        patch.object(plugin_mod, "_auto_verify", return_value="v-1") as verify,
        patch.object(
            plugin_mod, "_auto_unblock_children", return_value=["c1"]
        ) as unblock,
        patch.object(
            plugin_mod, "_auto_complete_parent", return_value=["p1"]
        ) as complete,
        patch.object(plugin_mod, "_get_conn") as get_conn,
    ):
        get_conn.return_value = (MagicMock(), MagicMock())
        plugin_mod._on_kanban_task_completed(task_id="t-1")

        verify.assert_called_once()
        unblock.assert_called_once()
        complete.assert_called_once()


# ---------------------------------------------------------------------------
# Hook handlers - transform_tool_result
# ---------------------------------------------------------------------------


def test_transform_appends_workflow_actions(plugin_mod):
    plugin_mod._clear_actions()
    plugin_mod._append_action("auto_verify", created_task="v-1")
    plugin_mod._append_action("auto_unblock", unblocked_task="c1")

    result = plugin_mod._on_transform_tool_result(
        tool_name="kanban_complete",
        result=json.dumps({"success": True, "task_id": "t-1"}),
    )
    parsed = json.loads(result) if result else {}
    assert parsed.get("workflow_actions") == [
        {"action": "auto_verify", "created_task": "v-1"},
        {"action": "auto_unblock", "unblocked_task": "c1"},
    ]


def test_transform_skips_non_complete(plugin_mod):
    result = plugin_mod._on_transform_tool_result(
        tool_name="kanban_create",
        result=json.dumps({"task_id": "t-1"}),
    )
    assert result is None


# ---------------------------------------------------------------------------
# Plugin registration
# ---------------------------------------------------------------------------


def test_register_hooks(plugin_mod):
    ctx = MagicMock()
    plugin_mod.register(ctx)
    assert ctx.register_hook.call_count >= 5
    hook_names = [call[0][0] for call in ctx.register_hook.call_args_list]
    assert "pre_tool_call" in hook_names
    assert "kanban_task_completed" in hook_names
    assert "transform_tool_result" in hook_names
