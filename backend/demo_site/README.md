# Demo site (fictional)

A small static site for a **fictional** business, "Northwind Cycle Works", used
for local demos and tests. It deliberately contains audit problems (a missing
alt text, a JavaScript-only page, a broken link, a robots.txt rule blocking
GPTBot) and a hidden prompt-injection paragraph on `about.html`.

`sitemap.xml` uses `__ROOT__`, which `citemind.demo_server` replaces with the
address the site is served from.
