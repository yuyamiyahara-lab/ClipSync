"""クリップボードへ載せるかどうかの判定と、設定ファイルの検証。"""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import main
from main import (
    ApplyState,
    ConfigError,
    coerce_snapshot,
    describe_receipt,
    ensure_aware,
    evaluate_update,
    explain_passcode,
    extract_updated_at,
    handle_snapshot,
    load_config,
    preview_text,
    same_clipboard_text,
    to_windows_newlines,
)

ROOT = Path(__file__).resolve().parents[1]
PASSCODE = "test-passcode-ok1"


class FakeSnap:
    def __init__(self, data: dict | None, exists: bool, update_time: datetime | None) -> None:
        self._data = data
        self.exists = exists
        self.update_time = update_time

    def to_dict(self) -> dict | None:
        return self._data


class EvaluateUpdateTest(unittest.TestCase):
    def setUp(self) -> None:
        self.started = datetime(2026, 12, 13, 0, 0, tzinfo=timezone.utc)

    def decide(self, **overrides: object) -> main.Decision:
        params = {
            "text": "hello",
            "token": PASSCODE,
            "updated_at": self.started + timedelta(seconds=1),
            "started_at": self.started,
            "expected_token": PASSCODE,
            "last_applied_at": None,
        }
        params.update(overrides)
        return evaluate_update(**params)  # type: ignore[arg-type]

    def test_apply_when_newer_than_start(self) -> None:
        self.assertEqual(self.decide().code, "apply")

    def test_skip_when_equal_to_start(self) -> None:
        decision = self.decide(updated_at=self.started)
        self.assertEqual(decision.code, "old")

    def test_skip_when_older_than_start(self) -> None:
        decision = self.decide(updated_at=self.started - timedelta(seconds=1))
        self.assertEqual(decision.code, "old")

    def test_skip_empty_and_non_string(self) -> None:
        self.assertEqual(self.decide(text="").code, "empty")
        self.assertEqual(self.decide(text=None).code, "empty")

    def test_whitespace_is_not_empty(self) -> None:
        self.assertEqual(self.decide(text=" ").code, "apply")

    def test_skip_too_long(self) -> None:
        decision = self.decide(text="a" * (main.MAX_TEXT_CHARS + 1))
        self.assertEqual(decision.code, "too_long")

    def test_exact_limit_is_applied(self) -> None:
        self.assertEqual(self.decide(text="a" * main.MAX_TEXT_CHARS).code, "apply")

    def test_skip_token_mismatch_without_echoing_secret(self) -> None:
        decision = self.decide(token="other-passcode-ok")
        self.assertEqual(decision.code, "token")
        self.assertNotIn("other-passcode-ok", decision.message)
        self.assertNotIn(PASSCODE, decision.message)

    def test_skip_missing_timestamp(self) -> None:
        self.assertEqual(self.decide(updated_at=None).code, "no_timestamp")

    def test_skip_duplicate(self) -> None:
        updated = self.started + timedelta(seconds=2)
        decision = self.decide(updated_at=updated, last_applied_at=updated)
        self.assertEqual(decision.code, "duplicate")

    def test_apply_when_newer_than_last(self) -> None:
        updated = self.started + timedelta(seconds=3)
        decision = self.decide(updated_at=updated, last_applied_at=updated - timedelta(seconds=1))
        self.assertTrue(decision.apply)

    def test_naive_timestamp_is_compared_as_utc(self) -> None:
        naive = datetime(2026, 12, 13, 0, 0, 5)
        self.assertEqual(self.decide(updated_at=naive).code, "apply")


class TextFormatTest(unittest.TestCase):
    def test_preview_counts_characters(self) -> None:
        self.assertEqual(preview_text("あ" * 20), "あ" * 20)
        self.assertEqual(preview_text("あ" * 21), "あ" * 20 + "…")

    def test_preview_flattens_newlines_and_blank(self) -> None:
        self.assertEqual(preview_text("ab\ncd"), "ab cd")
        self.assertEqual(preview_text(" \n\t"), "（空白）")

    def test_receipt_keeps_percent_and_count(self) -> None:
        message = describe_receipt("100% です")
        self.assertIn("100%", message)
        self.assertIn("7文字", message)

    def test_windows_newlines(self) -> None:
        self.assertEqual(to_windows_newlines("a\nb"), "a\r\nb")
        self.assertEqual(to_windows_newlines("a\r\nb"), "a\r\nb")
        self.assertEqual(to_windows_newlines("a\rb"), "a\r\nb")
        self.assertTrue(same_clipboard_text("a\r\nb", "a\nb"))
        self.assertFalse(same_clipboard_text(None, "a"))


class SnapshotHelperTest(unittest.TestCase):
    def test_coerce_snapshot(self) -> None:
        marker = object()
        self.assertIsNone(coerce_snapshot(None))
        self.assertIsNone(coerce_snapshot([]))
        self.assertIs(coerce_snapshot([marker]), marker)
        self.assertIs(coerce_snapshot(marker), marker)
        self.assertIsNone(coerce_snapshot(RuntimeError("x")))

    def test_extract_updated_at_prefers_field(self) -> None:
        field = datetime(2026, 1, 2, tzinfo=timezone.utc)
        fallback = datetime(2026, 1, 1, tzinfo=timezone.utc)
        snap = FakeSnap({"updatedAt": field}, True, fallback)
        self.assertEqual(extract_updated_at(snap.to_dict(), snap), field)

    def test_extract_updated_at_falls_back_to_snapshot(self) -> None:
        fallback = datetime(2026, 1, 1, 1, 0)
        snap = FakeSnap({}, True, fallback)
        self.assertEqual(extract_updated_at({}, snap), ensure_aware(fallback))


class HandleSnapshotTest(unittest.TestCase):
    def test_old_document_does_not_touch_clipboard(self) -> None:
        started = datetime(2026, 12, 13, tzinfo=timezone.utc)
        updated = started - timedelta(minutes=1)
        snap = FakeSnap(
            {"text": "old", "token": PASSCODE, "updatedAt": updated},
            True,
            updated,
        )
        state = ApplyState()
        with patch("main.copy_to_clipboard", side_effect=AssertionError("clipboard")) as copy:
            handle_snapshot(snap, started_at=started, expected_token=PASSCODE, state=state)
            handle_snapshot(snap, started_at=started, expected_token=PASSCODE, state=state)
        copy.assert_not_called()
        self.assertIsNone(state.last_applied_at)

    def test_new_document_is_copied_once(self) -> None:
        started = datetime(2026, 12, 13, tzinfo=timezone.utc)
        updated = started + timedelta(seconds=2)
        snap = FakeSnap(
            {"text": "hello\nthere", "token": PASSCODE, "updatedAt": updated},
            True,
            updated,
        )
        state = ApplyState()
        with patch("main.copy_to_clipboard") as copy:
            handle_snapshot(snap, started_at=started, expected_token=PASSCODE, state=state)
            handle_snapshot(snap, started_at=started, expected_token=PASSCODE, state=state)
        copy.assert_called_once_with("hello\nthere")
        self.assertEqual(state.last_applied_at, updated)

    def test_missing_document(self) -> None:
        state = ApplyState()
        with patch("main.copy_to_clipboard", side_effect=AssertionError("clipboard")) as copy:
            handle_snapshot(
                FakeSnap(None, False, None),
                started_at=datetime(2026, 12, 13, tzinfo=timezone.utc),
                expected_token=PASSCODE,
                state=state,
            )
        copy.assert_not_called()


class ConfigTest(unittest.TestCase):
    def test_passcode_rules(self) -> None:
        self.assertIsNone(explain_passcode(PASSCODE))
        self.assertIsNotNone(explain_passcode("short"))
        self.assertIsNotNone(explain_passcode(main.PASSCODE_PLACEHOLDER))
        self.assertIsNotNone(explain_passcode(f" {PASSCODE}"))
        self.assertIsNotNone(explain_passcode("bad passcode!!!!!!"))

    def write_account(self, folder: Path, **overrides: object) -> Path:
        data = {
            "type": "service_account",
            "project_id": "demo",
            "private_key": "-----BEGIN PRIVATE KEY-----\nTEST\n-----END PRIVATE KEY-----\n",
            "client_email": "demo@demo.iam.gserviceaccount.com",
        }
        data.update(overrides)
        path = folder / "serviceAccount.json"
        path.write_text(json.dumps(data), encoding="utf-8")
        return path

    def test_load_config_and_bom(self) -> None:
        with tempfile.TemporaryDirectory() as folder_name:
            folder = Path(folder_name)
            self.write_account(folder)
            config_path = folder / "config.json"
            body = json.dumps({"serviceAccountPath": "serviceAccount.json", "passcode": PASSCODE})
            config_path.write_bytes(b"\xef\xbb\xbf" + body.encode("utf-8"))
            loaded = load_config(folder, environ={}, config_path=str(config_path))
            self.assertEqual(loaded.passcode, PASSCODE)
            self.assertEqual(loaded.service_account_path, folder / "serviceAccount.json")

    def test_env_passcode_overrides_file(self) -> None:
        with tempfile.TemporaryDirectory() as folder_name:
            folder = Path(folder_name)
            self.write_account(folder)
            config_path = folder / "config.json"
            config_path.write_text(
                json.dumps({"serviceAccountPath": "serviceAccount.json", "passcode": PASSCODE}),
                encoding="utf-8",
            )
            other = "env-passcode-ok-1"
            loaded = load_config(
                folder,
                environ={"CLIPSYNC_PASSPHRASE": other},
                config_path=str(config_path),
            )
            self.assertEqual(loaded.passcode, other)

    def test_missing_config(self) -> None:
        with tempfile.TemporaryDirectory() as folder_name:
            with self.assertRaises(ConfigError) as caught:
                load_config(Path(folder_name), environ={}, config_path=str(Path(folder_name) / "config.json"))
        self.assertIn("config.json", str(caught.exception))

    def test_invalid_account_does_not_echo_private_key(self) -> None:
        with tempfile.TemporaryDirectory() as folder_name:
            folder = Path(folder_name)
            self.write_account(folder, client_email="")
            config_path = folder / "config.json"
            config_path.write_text(
                json.dumps({"serviceAccountPath": "serviceAccount.json", "passcode": PASSCODE}),
                encoding="utf-8",
            )
            with self.assertRaises(ConfigError) as caught:
                load_config(folder, environ={}, config_path=str(config_path))
        message = str(caught.exception)
        self.assertNotIn("BEGIN PRIVATE KEY", message)
        self.assertIn("client_email", message)

    def test_check_command(self) -> None:
        with tempfile.TemporaryDirectory() as folder_name:
            folder = Path(folder_name)
            self.write_account(folder)
            config_path = folder / "config.json"
            config_path.write_text(
                json.dumps({"serviceAccountPath": "serviceAccount.json", "passcode": PASSCODE}),
                encoding="utf-8",
            )
            keys = ("CLIPSYNC_PASSPHRASE", "CLIPSYNC_SERVICE_ACCOUNT", "CLIPSYNC_CONFIG")
            saved = {key: os.environ.get(key) for key in keys}
            for key in keys:
                os.environ.pop(key, None)
            try:
                code = main.main(["--check", "--config", str(config_path)])
            finally:
                for key, value in saved.items():
                    if value is None:
                        os.environ.pop(key, None)
                    else:
                        os.environ[key] = value
            self.assertEqual(code, 0)


class ProjectFileTest(unittest.TestCase):
    def test_rules_require_passcode_path_and_reject_placeholder(self) -> None:
        text = (ROOT / "firestore.rules").read_text(encoding="utf-8")
        self.assertIn("REPLACE_WITH_YOUR_PASSPHRASE", text)
        self.assertIn("isConfigured", text)
        self.assertIn("match /inbox/{passcode}", text)
        self.assertIn("updatedAt == request.time", text)
        self.assertIn("allow list, delete: if false", text)

    def test_manifest_share_target_and_icons(self) -> None:
        manifest = json.loads((ROOT / "web" / "manifest.json").read_text(encoding="utf-8"))
        share = manifest["share_target"]
        self.assertEqual(share["method"], "POST")
        self.assertEqual(share["action"], "./share-target")
        self.assertEqual(share["enctype"], "multipart/form-data")
        self.assertEqual(share["params"]["text"], "text")
        icon_sources = {icon["src"] for icon in manifest["icons"]}
        self.assertIn("icon.png", icon_sources)
        self.assertIn("icon-192.png", icon_sources)

    def test_share_cache_names_match(self) -> None:
        app = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
        sw = (ROOT / "web" / "sw.js").read_text(encoding="utf-8")
        self.assertIn("clipsync-share-v1", app)
        self.assertIn("clipsync-share-v1", sw)
        self.assertIn("share-payload", app)
        self.assertIn("share-payload", sw)

    def test_icons_are_png(self) -> None:
        for name in ("icon.png", "icon-192.png", "icon-maskable.png"):
            header = (ROOT / "web" / name).read_bytes()[:8]
            self.assertEqual(header, b"\x89PNG\r\n\x1a\n", name)


if __name__ == "__main__":
    unittest.main()
