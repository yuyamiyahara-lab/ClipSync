"""スマホから届いたテキストを、Windowsのクリップボードへコピーする。

Firestoreの inbox/{パスコード} を監視する。起動時刻より後の更新だけを反映し、
起動前からある文書ではクリップボードを上書きしない。
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import re
import sys
import time
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from queue import Empty, Queue

COLLECTION = "inbox"
MAX_TEXT_CHARS = 100_000
PREVIEW_CHARS = 20
PASSCODE_PLACEHOLDER = "REPLACE_WITH_YOUR_PASSPHRASE"
PASSCODE_RE = re.compile(r"^[A-Za-z0-9_-]{16,128}$")
LOGGER = logging.getLogger("clipsync")


class ConfigError(Exception):
    """設定不足や認証情報の不備。再実行で直せるもの。"""


class ClipboardError(Exception):
    """クリップボードへの書き込み失敗。"""


@dataclass(frozen=True)
class Decision:
    apply: bool
    code: str
    message: str


@dataclass(frozen=True)
class AppConfig:
    passcode: str
    service_account_path: Path
    config_path: Path


@dataclass
class ApplyState:
    last_applied_at: datetime | None = None
    last_log_key: str | None = None


def explain_passcode(value: object) -> str | None:
    if not isinstance(value, str) or value.strip() == "":
        return "パスコードが空です。config.json の passcode を設定してください。"
    if value != value.strip():
        return "パスコードの前後に空白があります。空白なしの文字列にしてください。"
    if value == PASSCODE_PLACEHOLDER or "REPLACE_WITH" in value:
        return "パスコードが初期値のままです。16文字以上の別の文字列に変更してください。"
    if PASSCODE_RE.fullmatch(value) is None:
        return "パスコードは16文字以上128文字以下の英数字、ハイフン、アンダースコアだけにしてください。"
    return None


def ensure_aware(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def coerce_snapshot(value: object) -> object | None:
    """文書監視のコールバック引数が1件の場合とリストの場合の両方を受ける。"""
    if value is None or isinstance(value, (str, bytes, BaseException)):
        return None
    if isinstance(value, (list, tuple)):
        return value[0] if value else None
    return value


def extract_updated_at(data: object, snapshot: object) -> datetime | None:
    if isinstance(data, dict):
        value = data.get("updatedAt")
        if isinstance(value, datetime):
            return ensure_aware(value)
    update_time = getattr(snapshot, "update_time", None)
    if isinstance(update_time, datetime):
        return ensure_aware(update_time)
    return None


def evaluate_update(
    *,
    text: object,
    token: object,
    updated_at: datetime | None,
    started_at: datetime,
    expected_token: str,
    last_applied_at: datetime | None,
    max_chars: int = MAX_TEXT_CHARS,
) -> Decision:
    if not isinstance(text, str) or text == "":
        return Decision(False, "empty", "本文が空のためスキップしました。")
    if len(text) > max_chars:
        return Decision(False, "too_long", f"本文が長すぎるためスキップしました（{len(text)}文字）。")
    if token != expected_token:
        return Decision(False, "token", "パスコードが一致しないためスキップしました。")
    if updated_at is None:
        return Decision(False, "no_timestamp", "更新時刻がないためスキップしました。")
    updated_at = ensure_aware(updated_at)
    started_at = ensure_aware(started_at)
    if last_applied_at is not None:
        last_applied_at = ensure_aware(last_applied_at)
    if updated_at <= started_at:
        return Decision(False, "old", "起動前の既存データのためスキップしました。")
    if last_applied_at is not None and updated_at <= last_applied_at:
        return Decision(False, "duplicate", "適用済みの更新のためスキップしました。")
    return Decision(True, "apply", "適用します。")


def preview_text(text: str, limit: int = PREVIEW_CHARS) -> str:
    flat = text.replace("\r\n", " ").replace("\n", " ").replace("\r", " ").replace("\t", " ")
    if flat.strip() == "":
        return "（空白）"
    if len(flat) <= limit:
        return flat
    return flat[:limit] + "…"


def describe_receipt(text: str) -> str:
    return f"受信 {len(text)}文字 「{preview_text(text)}」"


def to_windows_newlines(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n").replace("\n", "\r\n")


def same_clipboard_text(actual: object, expected: str) -> bool:
    if not isinstance(actual, str):
        return False

    def normalize(value: str) -> str:
        return value.replace("\r\n", "\n").replace("\r", "\n")

    return normalize(actual) == normalize(expected)


def resolve_path(base: Path, value: str) -> Path:
    candidate = Path(value)
    if candidate.is_absolute():
        return candidate
    return (base / candidate).resolve()


def resolve_config_path(base_dir: Path, env: Mapping[str, str], cli_path: str | None) -> Path:
    if cli_path:
        return resolve_path(base_dir, cli_path)
    env_path = env.get("CLIPSYNC_CONFIG")
    if env_path:
        return resolve_path(base_dir, env_path)
    return base_dir / "config.json"


def validate_service_account(path: Path) -> None:
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except OSError as error:
        raise ConfigError(f"サービスアカウント鍵を読めません: {path}") from error
    except json.JSONDecodeError as error:
        raise ConfigError(f"サービスアカウント鍵がJSONとして読めません: {path}") from error
    if not isinstance(data, dict) or data.get("type") != "service_account":
        raise ConfigError(
            "サービスアカウント鍵の形式ではありません。Firebaseコンソールから秘密鍵JSONをダウンロードしてください。"
        )
    missing = [key for key in ("project_id", "private_key", "client_email") if not data.get(key)]
    if missing:
        raise ConfigError(f"サービスアカウント鍵に {', '.join(missing)} がありません。")


def load_config(
    base_dir: Path,
    environ: Mapping[str, str] | None = None,
    config_path: str | None = None,
) -> AppConfig:
    env = os.environ if environ is None else environ
    path = resolve_config_path(base_dir, env, config_path)
    if not path.is_file():
        raise ConfigError(
            f"設定ファイルがありません: {path}\n"
            "pc/config.example.json を pc/config.json にコピーし、パスコードを入れてください。"
        )
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except OSError as error:
        raise ConfigError(f"設定ファイルを読めません: {path}") from error
    except json.JSONDecodeError as error:
        raise ConfigError(f"設定ファイルがJSONとして読めません: {path}") from error
    if not isinstance(data, dict):
        raise ConfigError("設定ファイルの中身はオブジェクトである必要があります。")

    passcode = env.get("CLIPSYNC_PASSPHRASE") or data.get("passcode")
    message = explain_passcode(passcode)
    if message:
        raise ConfigError(message)

    account_value = env.get("CLIPSYNC_SERVICE_ACCOUNT") or data.get("serviceAccountPath")
    if not isinstance(account_value, str) or not account_value.strip():
        raise ConfigError("serviceAccountPath に、サービスアカウント鍵JSONのパスを書いてください。")
    account_path = resolve_path(path.parent, account_value.strip())
    if not account_path.is_file():
        raise ConfigError(
            f"サービスアカウント鍵が見つかりません: {account_path}\n"
            "Firebaseコンソールのサービスアカウントから秘密鍵JSONをダウンロードし、"
            "pc/serviceAccount.json として保存してください。"
        )
    validate_service_account(account_path)
    return AppConfig(passcode=str(passcode), service_account_path=account_path, config_path=path)


def configure_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        try:
            reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            LOGGER.debug("標準出力の文字コード変更に失敗しました", exc_info=True)


def setup_logging(base_dir: Path) -> None:
    if getattr(setup_logging, "ready", False):
        return
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    formatter = logging.Formatter("%(asctime)s %(levelname)s %(message)s", "%Y-%m-%d %H:%M:%S")
    file_handler = logging.FileHandler(base_dir / "clipsync.log", encoding="utf-8")
    file_handler.setFormatter(formatter)
    root.addHandler(file_handler)
    if sys.stdout is not None:
        stream = logging.StreamHandler(sys.stdout)
        stream.setFormatter(formatter)
        root.addHandler(stream)
    for name in ("google", "urllib3", "grpc", "google.api_core", "google.auth"):
        logging.getLogger(name).setLevel(logging.WARNING)
    LOGGER.setLevel(logging.INFO)
    setup_logging.ready = True  # type: ignore[attr-defined]


def log_once(state: ApplyState, key: str, message: str, level: int = logging.INFO) -> None:
    if state.last_log_key == key:
        return
    state.last_log_key = key
    LOGGER.log(level, "%s", message)


def import_pyperclip() -> object:
    try:
        import pyperclip
    except ImportError as error:
        raise ConfigError(
            "pyperclip が入っていません。pc フォルダで "
            ".venv\\Scripts\\python.exe -m pip install -r requirements.txt を実行してください。"
        ) from error
    return pyperclip


def copy_to_clipboard(text: str) -> None:
    pyperclip = import_pyperclip()
    payload = to_windows_newlines(text)
    last_error: Exception | None = None
    for attempt in range(1, 6):
        try:
            pyperclip.copy(payload)
        except Exception as error:
            last_error = error
            time.sleep(0.2 * attempt)
            continue
        try:
            copied = pyperclip.paste()
        except Exception as error:
            LOGGER.warning("クリップボードへ書き込みました。確認の読み取りはできませんでした: %s", error)
            return
        if same_clipboard_text(copied, payload):
            return
        last_error = ClipboardError("書き込み後の読み戻しが一致しませんでした")
        time.sleep(0.2 * attempt)
    raise ClipboardError("クリップボードへ書き込めませんでした") from last_error


def safe_error_text(error: Exception) -> str:
    detail = str(error)
    if "PRIVATE KEY" in detail or "private_key" in detail:
        return error.__class__.__name__
    return detail


def init_firestore(config: AppConfig) -> object:
    try:
        import firebase_admin
        from firebase_admin import credentials, firestore
    except ImportError as error:
        raise ConfigError(
            "firebase-admin が入っていません。pc フォルダで "
            ".venv\\Scripts\\python.exe -m pip install -r requirements.txt を実行してください。"
        ) from error
    try:
        if not firebase_admin._apps:
            credential = credentials.Certificate(str(config.service_account_path))
            firebase_admin.initialize_app(credential)
        return firestore.client()
    except Exception as error:
        raise ConfigError(
            "Firestoreへの接続準備に失敗しました。サービスアカウント鍵がこのプロジェクトのものか確認してください。"
            f" 詳細: {safe_error_text(error)}"
        ) from error


def handle_snapshot(
    snapshot: object,
    *,
    started_at: datetime,
    expected_token: str,
    state: ApplyState,
) -> None:
    if snapshot is None or not getattr(snapshot, "exists", False):
        log_once(state, "missing", "ドキュメントはまだありません。スマホからの送信を待っています。")
        return
    to_dict = getattr(snapshot, "to_dict", None)
    data = to_dict() if callable(to_dict) else None
    if not isinstance(data, dict):
        LOGGER.error("ドキュメントの形式が不正なためスキップしました。")
        return
    text = data.get("text")
    if isinstance(text, str):
        text = text.replace("\x00", "")
    updated_at = extract_updated_at(data, snapshot)
    decision = evaluate_update(
        text=text,
        token=data.get("token"),
        updated_at=updated_at,
        started_at=started_at,
        expected_token=expected_token,
        last_applied_at=state.last_applied_at,
    )
    if not decision.apply or not isinstance(text, str):
        level = logging.WARNING if decision.code in {"token", "too_long"} else logging.INFO
        stamp = updated_at.isoformat() if updated_at else ""
        log_once(state, f"{decision.code}:{stamp}", decision.message, level)
        return
    try:
        copy_to_clipboard(text)
    except (ClipboardError, ConfigError):
        LOGGER.exception("クリップボードへの書き込みに失敗しました")
        return
    state.last_applied_at = updated_at
    LOGGER.info("%s", describe_receipt(text))


def acquire_single_instance(base_dir: Path) -> object | None:
    if sys.platform != "win32":
        LOGGER.info("Windows以外では二重起動防止をスキップします。")
        return None
    import msvcrt

    path = base_dir / "clipsync.lock"
    handle = open(path, "a+b")
    try:
        handle.seek(0, os.SEEK_END)
        if handle.tell() == 0:
            handle.write(b"0")
            handle.flush()
        handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
    except OSError as error:
        handle.close()
        raise ConfigError(
            "すでにClipBridgeが起動しています。タスクマネージャーに pythonw.exe が残っていないか確認してください。"
        ) from error
    return handle


def release_lock(handle: object | None) -> None:
    if handle is None:
        return
    try:
        import msvcrt

        handle.seek(0)  # type: ignore[attr-defined]
        msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)  # type: ignore[attr-defined]
    except OSError:
        LOGGER.debug("ロックの解除に失敗しました", exc_info=True)
    finally:
        handle.close()  # type: ignore[attr-defined]


def run(config: AppConfig) -> None:
    started_at = datetime.now(timezone.utc)
    local_start = started_at.astimezone().strftime("%Y-%m-%d %H:%M:%S")
    LOGGER.info("監視を開始しました。%s より後に届いたテキストだけをクリップボードへ入れます。", local_start)
    import_pyperclip()
    db = init_firestore(config)
    doc_ref = db.collection(COLLECTION).document(config.passcode)
    updates: Queue[object] = Queue()
    state = ApplyState()

    def on_snapshot(*args: object) -> None:
        if args and isinstance(args[0], BaseException):
            LOGGER.error("監視中にエラーが起きました: %s", args[0])
            return
        try:
            updates.put(coerce_snapshot(args[0] if args else None))
        except Exception:
            LOGGER.exception("スナップショットの受け取りに失敗しました")

    watch = doc_ref.on_snapshot(on_snapshot)
    LOGGER.info("送信を待っています。この画面を閉じると停止します。")
    try:
        while True:
            try:
                snapshot = updates.get(timeout=0.5)
            except Empty:
                continue
            except KeyboardInterrupt:
                break
            try:
                handle_snapshot(
                    snapshot,
                    started_at=started_at,
                    expected_token=config.passcode,
                    state=state,
                )
            except Exception:
                LOGGER.exception("受信データの処理に失敗しました")
    except KeyboardInterrupt:
        LOGGER.info("停止します。")
    finally:
        try:
            watch.unsubscribe()
        except Exception:
            LOGGER.exception("監視の解除に失敗しました")
        LOGGER.info("監視を停止しました。")


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="スマホから届いたテキストをWindowsのクリップボードへコピーします。")
    parser.add_argument("--check", action="store_true", help="設定ファイルだけ確認して終了します")
    parser.add_argument("--config", help="設定ファイルのパス")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    configure_stdio()
    base_dir = Path(__file__).resolve().parent
    setup_logging(base_dir)
    args = parse_args(argv)
    try:
        config = load_config(base_dir, config_path=args.config)
    except ConfigError as error:
        LOGGER.error("%s", error)
        return 2
    if args.check:
        LOGGER.info("設定を確認しました。Firestoreには接続していません。")
        return 0

    lock = None
    try:
        lock = acquire_single_instance(base_dir)
        run(config)
    except ConfigError as error:
        LOGGER.error("%s", error)
        return 2
    except KeyboardInterrupt:
        LOGGER.info("停止しました。")
        return 0
    except Exception:
        LOGGER.exception("予期しないエラーで停止しました")
        return 1
    finally:
        release_lock(lock)
    return 0


if __name__ == "__main__":
    sys.exit(main())
