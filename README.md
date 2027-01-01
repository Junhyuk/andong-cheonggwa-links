# Andong Cheonggwa price-board links

The [public JSON catalog][catalog] lists official daily price-board URLs for 2025 and later. `latestYear` identifies the newest verified board, and `checkedAt` records the successful check in UTC. Each value in `boards` is an official HTTPS list URL.

At 09:30 KST on scheduled auction days, GitHub Actions searches Naver for `안동농청과 시세` and `안동청과합자회사 <current year>년 일일시세표`. It parses the links and prefers an official result for the current year. An official site result can also lead to the site's menu or an early check for the new year's board while search indexing catches up. Results from other markets are skipped.

The workflow verifies the official first-page listings and a representative daily price table from the newest board before publishing the same JSON format used by the Android app. If search cannot identify the official source or the newest board fails verification, the previous JSON stays published. Previously verified archive links are retained during archive outages.

The daily schedule remains one run at 09:30 KST. Scheduled, delayed and manual runs can start network requests from 09:30 until 17:00 KST (exclusive). The script checks the time again before each request and discards late results before replacing the catalog. Every Sunday and the [official New Year closure](https://www.andongff.com/data/editor/2612/c0c9cc8156c97e9d85adb79774280c7d_1797806588_4841.jpg) from January 1 through 3, 2027 are closed in Korea. On these dates the runner skips search, site reads and raw verification without changing the catalog or its timestamp.

The workflow can also run from the Actions tab. After publishing, it checks that the anonymous raw URL serves the committed JSON.

Run the fixtures with `python3 -m unittest discover -s tests -v`. Run the live check with `python3 refresh.py`.

[catalog]: https://raw.githubusercontent.com/Junhyuk/andong-cheonggwa-links/main/price-boards.json

## 경매 휴장 공지 반영

[auction-closures.json](auction-closures.json)에 이 시장의 공식 팝업 또는 공지사항에서 확인한 전일 경매 휴장일만 추가합니다. 한국 시간 기준 매주 일요일은 항상 휴장입니다. 별도의 웹 조회 없이 파일에서 날짜를 읽습니다.

- 공지별로 `dates`에 연도를 포함한 실제 휴장일을 각각 YYYY-MM-DD로 기록하고 `source`에 공식 공지 또는 이미지의 HTTPS 주소를 남깁니다. 한 날짜는 한 번만 기록합니다.
- 경매 재개일, 하역·선별 휴무, 일부 품목 휴무, 단순 게시 지연은 제외합니다. 공지가 사라져도 등록한 날짜는 유지합니다. 명시적 정정 공지가 있으면 해당 날짜만 수정하고 정정 근거를 커밋에 남깁니다.
- 공지 확인은 별도 예약 작업이 담당합니다. 이미지 날짜가 불명확하거나 공지끼리 충돌하면 기존 일정을 유지하고 검토합니다. 일요일과 등록된 휴장일에는 해당 시장 웹사이트를 조회하지 않습니다.
- 달력 변경 시 Validate auction calendar가 로컬 테스트만 실행합니다. 다음 수집부터 변경된 날짜를 사용합니다.
