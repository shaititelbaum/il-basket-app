self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open("il-basket-v1").then((cache) =>
      cache.addAll(["/", "/static/styles.css", "/static/app.js", "/static/manifest.webmanifest"])
    )
  );
});

self.addEventListener("fetch", (event) => {
  if (event.request.method !== "GET") return;
  event.respondWith(fetch(event.request).catch(() => caches.match(event.request)));
});
