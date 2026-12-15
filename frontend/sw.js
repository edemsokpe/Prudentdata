/* PrudentData service worker: makes the site installable and keeps pages available offline. */
"use strict";
const CACHE = "prudentdata-v3";
const FILES = ["/", "/index.html", "/track.html", "/css/style.css", "/js/app.js", "/icons/logo.svg"];

// Save the main pages when the app is first installed.
self.addEventListener("install", (event) => {
  event.waitUntil(caches.open(CACHE).then((cache) => cache.addAll(FILES)));
  self.skipWaiting();
});

// Remove old saved copies after an update.
self.addEventListener("activate", (event) => {
  event.waitUntil(caches.keys().then((keys) =>
    Promise.all(keys.filter((key) => key !== CACHE).map((key) => caches.delete(key)))));
  self.clients.claim();
});

// Try the network first and fall back to the saved copy. API calls are never saved.
self.addEventListener("fetch", (event) => {
  const url = new URL(event.request.url);
  if (event.request.method !== "GET" || url.origin !== location.origin) return;
  event.respondWith(
    fetch(event.request)
      .then((response) => {
        const copy = response.clone();
        caches.open(CACHE).then((cache) => cache.put(event.request, copy));
        return response;
      })
      .catch(() => caches.match(event.request))
  );
});
