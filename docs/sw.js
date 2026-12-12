// 앱을 홈 화면에 설치할 수 있게 해주는 파일. 공고 데이터는 항상 최신을 먼저 시도합니다.
const CACHE = 'ibchal-agent-v10';
const SHELL = ['./', 'index.html', 'pc.html', 'result.html', 'style.css', 'app.js', 'manifest.webmanifest', 'icon-180.png', 'icon-192.png', 'icon-512.png'];

self.addEventListener('install', (e) => {
  e.waitUntil(caches.open(CACHE).then((c) => c.addAll(SHELL)).then(() => self.skipWaiting()));
});
self.addEventListener('activate', (e) => {
  e.waitUntil(caches.keys().then((ks) => Promise.all(ks.filter((k) => k !== CACHE).map((k) => caches.delete(k))))
    .then(() => self.clients.claim()));
});
self.addEventListener('fetch', (e) => {
  const url = new URL(e.request.url);
  if (e.request.method !== 'GET' || url.origin !== location.origin) return;
  // 데이터와 화면 파일 모두 '네트워크 먼저, 안 되면 저장본'
  e.respondWith(
    fetch(e.request).then((res) => {
      if (res.ok && !url.pathname.endsWith('kakao.html')) {
        const copy = res.clone();
        const key = url.pathname.endsWith('bids.json') ? new Request(url.pathname) : e.request;
        caches.open(CACHE).then((c) => c.put(key, copy));
      }
      return res;
    }).catch(() => caches.match(url.pathname.endsWith('bids.json') ? new Request(url.pathname) : e.request))
  );
});
