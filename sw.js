// Network only, with a message when offline. Nothing is cached, so updates show at once.
self.addEventListener("fetch", e => {
  if (e.request.mode !== "navigate") return;
  e.respondWith(fetch(e.request).catch(() => new Response(
    "<meta name=viewport content='width=device-width'><p>You are offline. Reconnect and reload.</p>",
    { headers: { "Content-Type": "text/html" } })));
});
