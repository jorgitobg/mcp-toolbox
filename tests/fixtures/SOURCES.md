# Live-format fixtures

Recorded 2026-12-29 (Europe/Madrid) with two manual GET requests to `https://www.boe.es/diario_boe/xml.php?id=<ID>`. Tests read these files and never touch the network.

- `live_BOE-A-2026-23039.xml`: HTTP 200, `application/xml`. Trimmed: the `analisis` block and the signature paragraph (a personal name) were removed.
- `live_not_found.xml`: response for the nonexistent `BOE-A-2026-99999`, unmodified. It came back as HTTP 200, `text/html`, not as a 404.

Source: Agencia Estatal Boletín Oficial del Estado. Reuse conditions: https://www.boe.es/informacion/aviso_legal/index.php
