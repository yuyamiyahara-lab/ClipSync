// インストール可能なPWAにするため fetch を受け取る。
// 共有シートからの POST はここで受け、本文を Cache に置いてから画面を開く。
// キャッシュ名と share-payload は app.js と揃える。

const SHARE_CACHE = "clipsync-share-v1";

self.addEventListener("install", (event) => {
  event.waitUntil(self.skipWaiting());
});

self.addEventListener("activate", (event) => {
  event.waitUntil(self.clients.claim());
});

self.addEventListener("fetch", (event) => {
  const url = new URL(event.request.url);
  if (event.request.method !== "POST" || !isShareTarget(url)) {
    return;
  }
  event.respondWith(handleShareTarget(event.request));
});

function isShareTarget(url) {
  const expected = new URL("share-target", self.registration.scope);
  return url.origin === expected.origin && url.pathname === expected.pathname;
}

async function handleShareTarget(request) {
  const redirectTo = (flag) => Response.redirect(redirectTarget(flag), 303);
  try {
    const form = await request.formData();
    const payload = {
      title: asText(form.get("title")),
      text: asText(form.get("text")),
      url: asText(form.get("url")),
    };
    const cache = await caches.open(SHARE_CACHE);
    const payloadUrl = new URL("share-payload", self.registration.scope).href;
    await cache.put(
      payloadUrl,
      new Response(JSON.stringify(payload), {
        headers: { "Content-Type": "application/json" },
      }),
    );
    return redirectTo("1");
  } catch (error) {
    console.error("共有データの受け取りに失敗しました", error);
    return redirectTo("error");
  }
}

function redirectTarget(flag) {
  return new URL(`./?shared=${flag}`, self.registration.scope).href;
}

function asText(value) {
  return typeof value === "string" ? value : "";
}
