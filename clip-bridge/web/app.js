// スマホから Firestore の inbox/{パスコード} へ最新テキストを1件だけ書く。
// 共有シートの本文は sw.js が Cache に置く。キャッシュ名は sw.js と揃える。

export const MAX_TEXT_LENGTH = 100000;
export const PASSCODE_PLACEHOLDER = "REPLACE_WITH_YOUR_PASSPHRASE";
export const PASSCODE_PATTERN = /^[A-Za-z0-9_-]{16,128}$/;

const SHARE_CACHE = "clipsync-share-v1";
const PASSCODE_KEY = "clipsync.passcode";
const HISTORY_KEY = "clipsync.history";
const HINT_KEY = "clipsync.installHintDismissed";
const PENDING_KEY = "clipsync.pendingShare";
const HISTORY_LIMIT = 8;
const SEND_TIMEOUT_MS = 20000;
const SOURCE_LABEL = {
  paste: "貼り付け",
  share: "共有",
  manual: "手入力",
};

export function passcodeError(value) {
  if (typeof value !== "string" || value.length === 0) {
    return "パスコードを入力してください。";
  }
  if (value === PASSCODE_PLACEHOLDER || value.includes("REPLACE_WITH")) {
    return "テンプレートの初期値は使えません。別の文字列にしてください。";
  }
  if (!PASSCODE_PATTERN.test(value)) {
    return "16文字以上128文字以下の英数字、-、_ だけが使えます。";
  }
  return "";
}

export function isValidPasscode(value) {
  return passcodeError(value) === "";
}

export function isFirebaseConfigReady(config) {
  if (!config || typeof config !== "object") {
    return false;
  }
  return ["apiKey", "authDomain", "projectId", "appId"].every((key) => {
    const value = config[key];
    return typeof value === "string" && value.trim() !== "" && !value.includes("YOUR_");
  });
}

export function composeShared(payload) {
  const source = payload && typeof payload === "object" ? payload : {};
  const body = asText(source.text).trim();
  const link = asText(source.url).trim();
  const heading = asText(source.title).trim();
  const parts = [];
  if (body) {
    parts.push(body);
  }
  if (link && !body.includes(link)) {
    parts.push(link);
  }
  if (!body && !link && heading) {
    parts.push(heading);
  }
  return parts.join("\n").trim();
}

export function normalizeOutgoingText(value) {
  return asText(value).split("\u0000").join("");
}

function asText(value) {
  return typeof value === "string" ? value : "";
}

if (typeof document !== "undefined") {
  bootstrap().catch((error) => {
    console.error("画面の初期化に失敗しました", error);
    const status = document.querySelector("#status");
    if (status) {
      status.textContent = "画面の初期化に失敗しました。再読み込みしてください。";
    }
  });
}

async function bootstrap() {
  const ui = bindUi();
  let passcode = readStoredPasscode();
  let firestoreApi = null;
  let db = null;
  let firebaseReady = false;
  let firebaseSettled = false;
  let firebaseInitPromise = null;
  let sending = false;

  renderHistory(ui);
  renderStatus();
  updateInstallHint(ui);
  const firebasePromise = initFirebase();
  const shared = await consumeShare(ui);

  if (shared) {
    setText(ui, shared);
    sessionStorage.setItem(PENDING_KEY, shared);
    if (!isValidPasscode(passcode)) {
      toast(ui, "共有されたテキストを受け取りました。パスコードを保存すると送信します。");
    }
  } else {
    const pending = sessionStorage.getItem(PENDING_KEY);
    if (pending) {
      setText(ui, pending);
    }
  }

  if (!isValidPasscode(passcode)) {
    openSetup(ui, passcode);
  } else if (shared) {
    sessionStorage.removeItem(PENDING_KEY);
    await firebasePromise;
    await sendText(shared, "share");
  }

  await firebasePromise;
  renderStatus();

  function bindUi() {
    const ui = {
      settingsButton: requiredElement("settings-button"),
      installHint: requiredElement("install-hint"),
      dismissHint: requiredElement("dismiss-hint"),
      status: requiredElement("status"),
      pasteButton: requiredElement("paste-button"),
      sendForm: requiredElement("send-form"),
      text: requiredElement("text"),
      counter: requiredElement("counter"),
      sendButton: requiredElement("send-button"),
      clearHistory: requiredElement("clear-history"),
      historyEmpty: requiredElement("history-empty"),
      history: requiredElement("history"),
      toast: requiredElement("toast"),
      dialog: requiredElement("setup-dialog"),
      passcodeForm: requiredElement("passcode-form"),
      passcodeInput: requiredElement("passcode-input"),
      passcodeVisible: requiredElement("passcode-visible"),
      passcodeError: requiredElement("passcode-error"),
      closeSetup: requiredElement("close-setup"),
      clearPasscode: requiredElement("clear-passcode"),
    };

    ui.pasteButton.addEventListener("click", () => {
      pasteAndSend().catch((error) => {
        console.error(error);
        toast(ui, "貼り付け送信に失敗しました。", "error");
      });
    });
    ui.sendForm.addEventListener("submit", (event) => {
      event.preventDefault();
      sendText(ui.text.value, "manual").catch((error) => {
        console.error(error);
        toast(ui, "送信に失敗しました。", "error");
      });
    });
    ui.text.addEventListener("input", () => updateCounter(ui));
    ui.settingsButton.addEventListener("click", () => openSetup(ui, passcode));
    ui.dismissHint.addEventListener("click", () => {
      localStorage.setItem(HINT_KEY, "1");
      ui.installHint.hidden = true;
    });
    ui.clearHistory.addEventListener("click", () => {
      try {
        localStorage.removeItem(HISTORY_KEY);
      } catch (error) {
        console.error(error);
      }
      renderHistory(ui);
      toast(ui, "履歴を消去しました。");
    });
    ui.passcodeForm.addEventListener("submit", (event) => {
      event.preventDefault();
      savePasscode().catch((error) => {
        console.error(error);
        toast(ui, "パスコードの保存に失敗しました。", "error");
      });
    });
    ui.passcodeVisible.addEventListener("change", () => {
      ui.passcodeInput.type = ui.passcodeVisible.checked ? "text" : "password";
    });
    ui.closeSetup.addEventListener("click", () => ui.dialog.close());
    ui.clearPasscode.addEventListener("click", () => {
      localStorage.removeItem(PASSCODE_KEY);
      passcode = "";
      ui.passcodeInput.value = "";
      renderStatus();
      ui.dialog.close();
      toast(ui, "パスコードを消去しました。");
    });
    updateCounter(ui);
    return ui;
  }

  function renderStatus() {
    if (location.protocol === "file:") {
      ui.status.textContent = "HTTPSかlocalhostで開いてください";
      return;
    }
    if (!isValidPasscode(passcode)) {
      ui.status.textContent = "パスコード未設定";
      return;
    }
    if (!firebaseSettled) {
      ui.status.textContent = "読み込み中…";
      return;
    }
    ui.status.textContent = firebaseReady ? "送信できます" : "Firebaseの設定を確認してください";
  }

  function initFirebase() {
    if (!firebaseInitPromise) {
      firebaseInitPromise = loadFirebase().finally(() => {
        firebaseSettled = true;
      });
    }
    return firebaseInitPromise;
  }

  async function loadFirebase() {
    if (location.protocol === "file:") {
      firebaseReady = false;
      return;
    }
    let config = null;
    try {
      const module = await import("./firebase-config.js");
      config = module.firebaseConfig;
    } catch (error) {
      console.error("firebase-config.js を読み込めませんでした", error);
      firebaseReady = false;
      return;
    }
    if (!isFirebaseConfigReady(config)) {
      console.error("firebase-config.js の apiKey / authDomain / projectId / appId が未入力です");
      firebaseReady = false;
      return;
    }
    try {
      const appMod = await import("https://www.gstatic.com/firebasejs/11.6.0/firebase-app.js");
      const fsMod = await import("https://www.gstatic.com/firebasejs/11.6.0/firebase-firestore.js");
      const app = appMod.initializeApp(config);
      db = fsMod.getFirestore(app);
      firestoreApi = {
        doc: fsMod.doc,
        setDoc: fsMod.setDoc,
        serverTimestamp: fsMod.serverTimestamp,
      };
      firebaseReady = true;
    } catch (error) {
      console.error("Firebaseの初期化に失敗しました", error);
      firebaseReady = false;
      toast(ui, "Firebaseを読み込めませんでした。通信状況を確認してください。", "error");
    }
  }

  async function pasteAndSend() {
    if (sending) {
      return;
    }
    if (!navigator.clipboard || typeof navigator.clipboard.readText !== "function") {
      toast(ui, "このブラウザはクリップボードの読み取りに対応していません。下の欄に貼り付けてください。", "error");
      return;
    }
    try {
      const text = await navigator.clipboard.readText();
      setText(ui, text);
      await sendText(text, "paste");
    } catch (error) {
      console.error(error);
      const denied = error && error.name === "NotAllowedError";
      toast(
        ui,
        denied
          ? "クリップボードを読めませんでした。下の欄を長押しして貼り付けてください。"
          : "クリップボードの読み取りに失敗しました。下の欄に貼り付けてください。",
        "error",
      );
    }
  }

  async function sendText(rawText, source) {
    const text = normalizeOutgoingText(rawText);
    if (!text) {
      toast(ui, "送信するテキストが空です。", "error");
      return false;
    }
    if (text.length > MAX_TEXT_LENGTH) {
      toast(ui, `テキストが長すぎます（${text.length}文字）。${MAX_TEXT_LENGTH}文字以内にしてください。`, "error");
      return false;
    }
    if (!isValidPasscode(passcode)) {
      openSetup(ui, passcode);
      toast(ui, "先にパスコードを保存してください。", "error");
      return false;
    }
    await initFirebase();
    renderStatus();
    if (!firebaseReady || !db || !firestoreApi) {
      toast(ui, "Firebaseの設定が未完了です。web/firebase-config.js を確認してください。", "error");
      return false;
    }
    sending = true;
    setBusy(ui, true);
    try {
      await withTimeout(
        firestoreApi.setDoc(firestoreApi.doc(db, "inbox", passcode), {
          text,
          token: passcode,
          source,
          updatedAt: firestoreApi.serverTimestamp(),
        }),
        SEND_TIMEOUT_MS,
        "送信がタイムアウトしました。通信状況を確認してください。",
      );
      pushHistory(ui, { text, source, ok: true, message: "" });
      toast(ui, "PCへ送りました。");
      return true;
    } catch (error) {
      console.error(error);
      const message = formatSendError(error);
      pushHistory(ui, { text, source, ok: false, message });
      toast(ui, message, "error");
      return false;
    } finally {
      sending = false;
      setBusy(ui, false);
    }
  }

  async function savePasscode() {
    const value = ui.passcodeInput.value.trim();
    const message = passcodeError(value);
    if (message) {
      showPasscodeError(ui, message);
      return;
    }
    localStorage.setItem(PASSCODE_KEY, value);
    passcode = value;
    ui.passcodeInput.value = "";
    ui.dialog.close();
    renderStatus();
    toast(ui, "パスコードを保存しました。");
    const pending = sessionStorage.getItem(PENDING_KEY);
    if (pending) {
      sessionStorage.removeItem(PENDING_KEY);
      const current = normalizeOutgoingText(ui.text.value);
      await sendText(current || pending, "share");
    }
  }
}

function requiredElement(id) {
  const element = document.getElementById(id);
  if (!element) {
    throw new Error(`#${id} が見つかりません。`);
  }
  return element;
}

function readStoredPasscode() {
  try {
    const stored = localStorage.getItem(PASSCODE_KEY) || "";
    if (!isValidPasscode(stored)) {
      if (stored) {
        localStorage.removeItem(PASSCODE_KEY);
      }
      return "";
    }
    return stored;
  } catch (error) {
    console.error("保存済みパスコードを読めませんでした", error);
    return "";
  }
}

function updateInstallHint(ui) {
  const standalone = window.matchMedia("(display-mode: standalone)").matches || window.navigator.standalone === true;
  let dismissed = false;
  try {
    dismissed = localStorage.getItem(HINT_KEY) === "1";
  } catch (error) {
    console.error(error);
  }
  ui.installHint.hidden = standalone || dismissed;
}

function openSetup(ui, passcode) {
  ui.clearPasscode.hidden = !isValidPasscode(passcode);
  ui.passcodeError.hidden = true;
  ui.passcodeError.textContent = "";
  if (typeof ui.dialog.showModal === "function") {
    if (!ui.dialog.open) {
      ui.dialog.showModal();
    }
  } else {
    ui.dialog.setAttribute("open", "");
  }
  ui.passcodeInput.focus();
}

function showPasscodeError(ui, message) {
  ui.passcodeError.hidden = false;
  ui.passcodeError.textContent = message;
}

function setText(ui, value) {
  ui.text.value = normalizeOutgoingText(value);
  updateCounter(ui);
}

function updateCounter(ui) {
  ui.counter.textContent = `${ui.text.value.length.toLocaleString("ja-JP")} / ${MAX_TEXT_LENGTH.toLocaleString("ja-JP")}`;
}

function setBusy(ui, busy) {
  ui.pasteButton.disabled = busy;
  ui.sendButton.disabled = busy;
  ui.pasteButton.setAttribute("aria-busy", busy ? "true" : "false");
  ui.pasteButton.textContent = busy ? "送信中…" : "貼り付けて送信";
}

function toast(ui, message, kind) {
  ui.toast.textContent = message;
  ui.toast.hidden = false;
  ui.toast.dataset.kind = kind === "error" ? "error" : "ok";
  window.clearTimeout(ui.toastTimer);
  ui.toastTimer = window.setTimeout(() => {
    ui.toast.hidden = true;
  }, 4600);
}

function registerServiceWorker() {
  if (!("serviceWorker" in navigator) || location.protocol === "file:") {
    return;
  }
  navigator.serviceWorker.register("./sw.js", { updateViaCache: "none" }).catch((error) => {
    console.error("Service Workerの登録に失敗しました", error);
  });
}

async function consumeShare(ui) {
  const params = new URLSearchParams(location.search);
  const flag = params.get("shared");
  if (!flag) {
    return "";
  }
  const cleanUrl = new URL("./", location.href);
  history.replaceState({}, "", cleanUrl.href);
  if (flag === "error") {
    toast(ui, "共有データの受け取りに失敗しました。", "error");
    return "";
  }
  try {
    const payload = await readAndDeleteSharePayload();
    if (!payload) {
      toast(ui, "共有された内容を取得できませんでした。アプリを入れ直してから、もう一度共有してください。", "error");
      return "";
    }
    const text = normalizeOutgoingText(composeShared(payload));
    if (!text) {
      toast(ui, "共有されたテキストが空でした。", "error");
      return "";
    }
    return text;
  } catch (error) {
    console.error(error);
    toast(ui, "共有された内容を読み取れませんでした。", "error");
    return "";
  }
}

async function readAndDeleteSharePayload() {
  if (!("caches" in window)) {
    return null;
  }
  const cache = await caches.open(SHARE_CACHE);
  const payloadUrl = new URL("share-payload", new URL("./", location.href)).href;
  const response = await cache.match(payloadUrl);
  if (!response) {
    return null;
  }
  await cache.delete(payloadUrl);
  return response.json();
}

function formatSendError(error) {
  if (error instanceof Error && error.message.startsWith("送信がタイムアウト")) {
    return error.message;
  }
  const code = error && typeof error === "object" && "code" in error ? String(error.code) : "";
  if (code.includes("permission-denied")) {
    return "拒否されました。パスコードがFirestoreルールと一致しているか、ルールをデプロイ済みか確認してください。";
  }
  if (code.includes("unavailable") || code.includes("network-request-failed")) {
    return "Firestoreに接続できません。通信状況を確認してください。";
  }
  return "送信に失敗しました。しばらくしてからもう一度お試しください。";
}

function withTimeout(promise, ms, message) {
  let timer = 0;
  const timeout = new Promise((_, reject) => {
    timer = window.setTimeout(() => reject(new Error(message)), ms);
  });
  return Promise.race([promise, timeout]).finally(() => window.clearTimeout(timer));
}

function loadHistory() {
  try {
    const parsed = JSON.parse(localStorage.getItem(HISTORY_KEY) || "[]");
    return Array.isArray(parsed) ? parsed.filter((item) => item && typeof item.text === "string") : [];
  } catch (error) {
    console.error("履歴を読めませんでした", error);
    return [];
  }
}

function pushHistory(ui, entry) {
  const items = [
    {
      id: createId(),
      text: entry.text,
      source: entry.source,
      ok: entry.ok,
      message: entry.message,
      at: Date.now(),
    },
    ...loadHistory(),
  ].slice(0, HISTORY_LIMIT);
  try {
    localStorage.setItem(HISTORY_KEY, JSON.stringify(items));
  } catch (error) {
    console.error("履歴を保存できませんでした", error);
    const smaller = items.slice(0, 3).map((item) => ({ ...item, text: item.text.slice(0, 2000) }));
    try {
      localStorage.setItem(HISTORY_KEY, JSON.stringify(smaller));
    } catch (secondError) {
      console.error(secondError);
    }
  }
  renderHistory(ui);
}

function renderHistory(ui) {
  const items = loadHistory();
  ui.historyEmpty.hidden = items.length > 0;
  ui.history.replaceChildren();
  items.forEach((item) => {
    const li = document.createElement("li");
    const button = document.createElement("button");
    button.type = "button";
    button.className = "history-item";
    const meta = document.createElement("div");
    meta.className = "history-meta";
    const when = document.createElement("span");
    when.textContent = `${formatTime(item.at)} ${SOURCE_LABEL[item.source] || "送信"}`;
    meta.append(when);
    if (!item.ok) {
      const badge = document.createElement("span");
      badge.className = "badge";
      badge.textContent = "失敗";
      meta.append(badge);
    }
    const body = document.createElement("p");
    body.textContent = previewHistory(item.text);
    button.append(meta, body);
    button.addEventListener("click", () => {
      setText(ui, item.text);
      toast(ui, "入力欄へ戻しました。");
    });
    li.append(button);
    ui.history.append(li);
  });
}

function previewHistory(text) {
  const flat = text.replace(/\s+/g, " ").trim();
  if (!flat) {
    return "（空白）";
  }
  return flat.length > 80 ? `${flat.slice(0, 80)}…` : flat;
}

function formatTime(epochMs) {
  if (typeof epochMs !== "number") {
    return "";
  }
  return new Intl.DateTimeFormat("ja-JP", {
    month: "numeric",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  }).format(new Date(epochMs));
}

function createId() {
  if (window.crypto && typeof window.crypto.randomUUID === "function") {
    return window.crypto.randomUUID();
  }
  return `${Date.now()}-${Math.random().toString(16).slice(2)}`;
}

if (typeof document !== "undefined") {
  registerServiceWorker();
}
