# Andong Cheonggwa price-board links

The [public JSON catalog][catalog] lists official daily price-board URLs for 2025 and later. `latestYear` identifies the newest verified board, and `checkedAt` records the successful check in UTC. Each value in `boards` is an official HTTPS list URL.

GitHub Actions checks the official menu and the current Seoul year daily at 12:17 KST. The workflow verifies the latest board's dated postings and a representative daily price table before publishing. The last successful catalog stays published if the latest board fails verification. Once a newer board passes, previously verified archive links are retained during archive outages.

The workflow can also run from the Actions tab. After publishing, it checks that the anonymous raw URL serves the committed JSON.

Run the fixtures with `python3 -m unittest discover -s tests -v`. Run the live check with `python3 refresh.py`.

[catalog]: https://raw.githubusercontent.com/Junhyuk/andong-cheonggwa-links/main/price-boards.json
