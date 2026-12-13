import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import {
  composeShared,
  isFirebaseConfigReady,
  isValidPasscode,
  normalizeOutgoingText,
  passcodeError,
} from "../web/app.js";

test("共有テキストは本文を優先し、URLが本文に無ければ足す", () => {
  assert.equal(
    composeShared({ title: "Example", text: "本文", url: "https://example.com" }),
    "本文\nhttps://example.com",
  );
  assert.equal(
    composeShared({ title: "Example", text: "https://example.com を見て", url: "https://example.com" }),
    "https://example.com を見て",
  );
  assert.equal(composeShared({ title: "題名だけ", text: "  ", url: "" }), "題名だけ");
  assert.equal(composeShared({ title: "", text: "", url: "" }), "");
});

test("手入力の空白は残し、ヌル文字だけ除く", () => {
  assert.equal(normalizeOutgoingText(" a\u0000b "), " ab ");
  assert.equal(normalizeOutgoingText(null), "");
});

test("パスコードは16文字以上のURL安全文字だけ", () => {
  assert.equal(isValidPasscode("browser-test-pass"), true);
  assert.equal(isValidPasscode("short"), false);
  assert.equal(isValidPasscode("REPLACE_WITH_YOUR_PASSPHRASE"), false);
  assert.match(passcodeError("空白は-だめ-です!!"), /英数字/);
});

test("Firebase設定が空なら未完了", () => {
  assert.equal(isFirebaseConfigReady(null), false);
  assert.equal(
    isFirebaseConfigReady({
      apiKey: "",
      authDomain: "x.firebaseapp.com",
      projectId: "x",
      appId: "1",
    }),
    false,
  );
  assert.equal(
    isFirebaseConfigReady({
      apiKey: "key",
      authDomain: "x.firebaseapp.com",
      projectId: "x",
      appId: "1",
    }),
    true,
  );
});

test("共有ターゲットのキャッシュ名がSWと一致する", () => {
  const app = readFileSync(new URL("../web/app.js", import.meta.url), "utf8");
  const sw = readFileSync(new URL("../web/sw.js", import.meta.url), "utf8");
  assert.ok(app.includes("clipsync-share-v1"));
  assert.ok(sw.includes("clipsync-share-v1"));
  assert.ok(sw.includes('method !== "POST"'));
});
