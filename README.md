# Andong Cheonggwa price-board links

The [public JSON catalog][catalog] lists official daily price-board URLs for 2025 and later. `latestYear` identifies the newest verified board, and `checkedAt` records the successful check in UTC. Each value in `boards` is an official HTTPS list URL.

At 12:17 KST daily, GitHub Actions searches Naver for `안동농청과 시세` and `안동청과합자회사 <current year>년 일일시세표`. It parses the links and prefers an official result for the current year. An official site result can also lead to the site's menu or an early check for the new year's board while search indexing catches up. Results from other markets are skipped.

The workflow verifies the official first-page listings and a representative daily price table from the newest board before publishing the same JSON format used by the Android app. If search cannot identify the official source or the newest board fails verification, the previous JSON stays published. Previously verified archive links are retained during archive outages.

The workflow can also run from the Actions tab. After publishing, it checks that the anonymous raw URL serves the committed JSON.

Run the fixtures with `python3 -m unittest discover -s tests -v`. Run the live check with `python3 refresh.py`.

[catalog]: https://raw.githubusercontent.com/Junhyuk/andong-cheonggwa-links/main/price-boards.json
