"""Discover official price boards through web search and verify them before publication."""

import argparse
from dataclasses import dataclass, field
from datetime import date, datetime, time, timezone
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from zoneinfo import ZoneInfo

from auction_calendar import load_closures


HOME = "https://www.andongff.com/"
BOARD_PATH = "/bbs/board.php"
NAVER_SEARCH = "https://search.naver.com/search.naver"
CITY_DIRECTORY = "https://www.andong.go.kr/agritec/contents.do?mId=0800000000"
RAW_URL = "https://raw.githubusercontent.com/Junhyuk/andong-cheonggwa-links/main/price-boards.json"
FIRST_YEAR = 2025
CLOSED_SESSIONS = load_closures("andongff.com")
KST = ZoneInfo("Asia/Seoul")
END_TIME = time(17)
MAX_PAGE_BYTES = 4 * 1024 * 1024
VOID_TAGS = set("area base br col embed hr img input link meta param source track wbr".split())
DATE_KOREAN = re.compile(r"(\d{4})\s*년\s*(\d{1,2})\s*월\s*(\d{1,2})\s*일")
DATE_NUMERIC = re.compile(r"(\d{4})\s*[-./]\s*(\d{1,2})\s*[-./]\s*(\d{1,2})")


class CheckError(Exception):
    pass


class BoardNotPublished(CheckError):
    pass


class CollectionClosed(Exception):
    """Stop the entire run, including archive fallbacks, when the window ends."""


def collection_allowed(now):
    local = now.astimezone(KST)
    return (local.weekday() != 6 and local.date() not in CLOSED_SESSIONS
            and time(9, 30) <= local.time() < END_TIME)


def utc_now():
    return datetime.now(timezone.utc)


@dataclass
class Element:
    tag: str
    attrs: dict = field(default_factory=dict)
    children: list = field(default_factory=list)

    def elements(self, tag=None, *, id=None, css_class=None):
        for child in self.children:
            if isinstance(child, str):
                continue
            if (
                (tag is None or child.tag == tag)
                and (id is None or child.attrs.get("id") == id)
                and (css_class is None or css_class in (child.attrs.get("class") or "").split())
            ):
                yield child
            yield from child.elements(tag, id=id, css_class=css_class)

    def text(self):
        return "".join(child if isinstance(child, str) else child.text() for child in self.children)


class PageParser(HTMLParser):
    def __init__(self, source):
        super().__init__()
        self.root = Element("")
        self.stack = [self.root]
        self.feed(source)
        self.close()

    def handle_starttag(self, tag, attrs):
        element = Element(tag, dict(attrs))
        self.stack[-1].children.append(element)
        if tag not in VOID_TAGS:
            self.stack.append(element)

    def handle_startendtag(self, tag, attrs):
        self.stack[-1].children.append(Element(tag, dict(attrs)))

    def handle_endtag(self, tag):
        for index in range(len(self.stack) - 1, 0, -1):
            if self.stack[index].tag == tag:
                del self.stack[index:]
                break

    def handle_data(self, data):
        self.stack[-1].children.append(data)


class NoRedirects(HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, msg, headers, new_url):
        return None


def download(url):
    request = Request(
        url,
        headers={
            "User-Agent": "AndongCheonggwaLinks/1.0",
            "Accept-Language": "ko-KR,ko;q=0.9",
            "Cache-Control": "no-cache",
        },
    )
    try:
        opener = build_opener(NoRedirects())
        # An earlier search or listing request may have crossed the deadline.
        instant = utc_now()
        if not collection_allowed(instant):
            raise CollectionClosed()
        local = instant.astimezone(KST)
        remaining = (datetime.combine(local.date(), END_TIME, KST) - local).total_seconds()
        with opener.open(request, timeout=min(15, remaining)) as response:
            body = response.read(MAX_PAGE_BYTES + 1)
    except HTTPError as error:
        raise CheckError(f"HTTP {error.code} from {url}") from error
    except (URLError, OSError) as error:
        if not collection_allowed(utc_now()):
            raise CollectionClosed() from error
        raise CheckError(f"Could not read {url}: {error}") from error
    if not collection_allowed(utc_now()):
        raise CollectionClosed()
    if len(body) > MAX_PAGE_BYTES:
        raise CheckError(f"Response too large from {url}")
    return body


def fetch_html(url):
    try:
        return download(url).decode("utf-8")
    except UnicodeDecodeError as error:
        raise CheckError(f"Invalid UTF-8 from {url}") from error


def board_url(year):
    return f"{HOME.rstrip('/')}{BOARD_PATH}?bo_table=price_{year}"


def board_link(location, href, *, detail=False):
    try:
        url = urlsplit(urljoin(location, href or ""))
        if (
            url.scheme != "https"
            or url.netloc != "www.andongff.com"
            or url.path != BOARD_PATH
            or url.fragment
        ):
            return None
        pairs = parse_qsl(url.query, strict_parsing=True, keep_blank_values=True)
    except ValueError:
        return None
    query = dict(pairs)
    expected = {"bo_table", "wr_id"} if detail else {"bo_table"}
    if len(pairs) != len(expected) or query.keys() != expected:
        return None
    match = re.fullmatch(r"price_([0-9]{4})", query["bo_table"])
    if not match or (detail and not re.fullmatch(r"[1-9][0-9]{0,9}", query["wr_id"])):
        return None
    year = int(match.group(1))
    return (year, query.get("wr_id")) if year >= FIRST_YEAR else None


def menu_years(source):
    root = PageParser(source).root
    menus = [
        *root.elements("ul", css_class="main-menu"),
        *root.elements(id="mobile-menu"),
        *root.elements("nav"),
    ]
    years = set()
    for menu in menus:
        for anchor in menu.elements("a"):
            parsed = board_link(HOME, anchor.attrs.get("href"))
            if parsed:
                years.add(parsed[0])
    if not years:
        raise CheckError("The official homepage did not provide a recognizable price-board menu")
    return years


def result_links(source):
    for anchor in PageParser(source).root.elements("a"):
        try:
            url = urlsplit(urljoin(NAVER_SEARCH, anchor.attrs.get("href") or ""))
        except ValueError:
            continue
        if url.scheme in {"http", "https"}:
            yield url


def search_result_year(url):
    if url.netloc not in {"andongff.com", "www.andongff.com"} or url.path != BOARD_PATH:
        return None
    pairs = parse_qsl(url.query, keep_blank_values=True)
    args = dict(pairs)
    if len(args) != len(pairs) or args.keys() - {"bo_table", "wr_id", "page"}:
        return None
    # Search often indexes article URLs and later pages. Verify the canonical first page.
    parsed = board_link(HOME, f"{BOARD_PATH}?{urlencode({'bo_table': args.get('bo_table', '')})}")
    return parsed[0] if parsed else None


def official_home_result(url):
    return (
        url.netloc in {"andongff.com", "www.andongff.com"}
        and url.path in {"", "/"} and not url.query
    )


def discover_boards(current_year, fetch):
    sources = {}
    found_home = False
    found_directory = False
    queries = ("안동농청과 시세", f"안동청과합자회사 {current_year}년 일일시세표")
    for query in queries:
        search_url = f"{NAVER_SEARCH}?{urlencode({'where': 'web', 'query': query})}"
        try:
            links = list(result_links(fetch(search_url)))
        except CheckError as error:
            print(f"Naver search failed for {query!r}: {error}", flush=True)
            continue
        years = {year for link in links if (year := search_result_year(link)) is not None
                 and year <= current_year}
        found_home |= any(official_home_result(link) for link in links)
        found_directory |= any(link._replace(scheme="https", fragment="").geturl() == CITY_DIRECTORY
                               for link in links)
        for year in sorted(years, reverse=True):
            sources.setdefault(year, f"Naver result for {query!r}")
        print(f"Naver search {query!r}: official boards {sorted(years, reverse=True)}", flush=True)

    if current_year in sources:
        return sources

    if not found_home and not sources and found_directory:
        try:
            found_home = any(official_home_result(link) for link in result_links(fetch(CITY_DIRECTORY)))
        except CheckError as error:
            print(f"Andong City directory could not be read: {error}")
    if not found_home and not sources:
        raise CheckError("Naver web search did not identify the official Andong Cheonggwa site or a price board")

    # An official result can lead to new annual links before the web index catches up.
    try:
        for year in sorted(menu_years(fetch(HOME)), reverse=True):
            if year <= current_year:
                sources.setdefault(year, "official menu reached from a Naver result")
    except CheckError as error:
        print(f"Could not read the official menu: {error}")
    sources.setdefault(current_year, "current Seoul year on the official site found by Naver")
    return sources


def post_date(title):
    match = DATE_KOREAN.search(title) or DATE_NUMERIC.search(title)
    if match:
        try:
            return date(*(int(value) for value in match.groups()))
        except ValueError:
            pass
    return None


def newest_post(source, year):
    root = PageParser(source).root
    board = next(root.elements(id="bo_list"), None)
    if board is None:
        title = next(root.elements("title"), None)
        error_message = any(
            "존재하지 않는 게시판입니다" in paragraph.text() for paragraph in root.elements("p")
        )
        if title is not None and "오류안내" in title.text() and error_message:
            raise BoardNotPublished(f"{year} board does not exist yet")
        raise CheckError(f"Missing list for {year}")

    total_element = next(board.elements(id="bo_list_total"), None)
    total = re.fullmatch(
        r"Total\s*([0-9,]+)건\s*1\s*페이지",
        " ".join(total_element.text().split()) if total_element is not None else "",
    )
    captions = ("".join(caption.text().split()) for caption in board.elements("caption"))
    if total is None or f"{year}년일일시세표목록" not in captions:
        raise CheckError(f"Unexpected list heading for {year}")

    posts = {}
    url = board_url(year)
    for subject in board.elements("td", css_class="td_subject"):
        for anchor in subject.elements("a"):
            parsed = board_link(url, anchor.attrs.get("href"), detail=True)
            published = post_date(anchor.text())
            if parsed is None or parsed[0] != year or published is None or published.year != year:
                raise CheckError(f"Unexpected posting link or date in {year}")
            post_id = parsed[1]
            if post_id in posts:
                raise CheckError(f"Duplicate posting ID in {year}: {post_id}")
            posts[post_id] = published

    count = int(total.group(1).replace(",", ""))
    if count == 0 and not posts and next(board.elements("td", css_class="empty_table"), None) is not None:
        raise BoardNotPublished(f"{year} board has no postings yet")
    if not 0 < len(posts) <= count:
        raise CheckError(f"Missing or unexpected posting count for {year}")

    post_id = max(posts, key=lambda candidate: (posts[candidate], int(candidate)))
    return posts[post_id], f"{url}&wr_id={post_id}"


def contains_price_table(content):
    for table in content.elements("table"):
        header_seen = False
        for row in table.elements("tr"):
            cells = [
                "".join(cell.text().split()) for cell in row.children
                if isinstance(cell, Element) and cell.tag in {"td", "th"}
            ]
            if header_seen and sum(bool(re.fullmatch(r"[1-9]\d*(?:,\d{3})*", cell)) for cell in cells) >= 3:
                return True
            labels = set(cells)
            if {"품목", "품종", "최고가", "최저가"} <= labels and {"평균가", "평균단가"} & labels:
                header_seen = True
    return False


def verify_post(source, expected_date):
    root = PageParser(source).root
    article = next(root.elements(id="bo_v"), None)
    if article is not None:
        heading = next(article.elements(id="bo_v_title"), None)
        content = next(article.elements(id="bo_v_con"), None)
        if heading is not None and content is not None:
            title = next(heading.elements(css_class="bo_v_tit"), heading)
            if post_date(title.text()) == expected_date and contains_price_table(content):
                return
    raise CheckError(f"The posting for {expected_date} did not contain a matching daily price table")


def read_catalog(target):
    if not target.exists():
        return {}
    try:
        previous = json.loads(target.read_bytes())
        checked_at = datetime.fromisoformat(previous["checkedAt"])
        boards = previous["boards"]
        if (
            type(previous["schemaVersion"]) is not int
            or previous["schemaVersion"] != 1
            or checked_at.utcoffset() != timezone.utc.utcoffset(None)
            or not isinstance(boards, dict)
            or not boards
            or type(previous["latestYear"]) is not int
        ):
            raise ValueError("unexpected schema")
        for year, url in boards.items():
            if not re.fullmatch(r"[0-9]{4}", year) or int(year) < FIRST_YEAR or url != board_url(int(year)):
                raise ValueError(f"unexpected board link for {year}")
        if previous["latestYear"] != max(map(int, boards)):
            raise ValueError("unexpected latest year")
    except (KeyError, ValueError, TypeError, AttributeError) as error:
        raise CheckError(f"Invalid previous {target.name}: {error}") from error
    return boards


def update_catalog(target, *, now=None, fetch=fetch_html):
    started = now or utc_now()
    if not collection_allowed(started):
        return None
    previous = read_catalog(target)
    current_year = started.astimezone(KST).year
    if previous and max(map(int, previous)) > current_year:
        raise CheckError("The previous catalog is ahead of the current Seoul year")
    sources = discover_boards(current_year, fetch)
    years = set(sources) | set(map(int, previous))
    boards = previous.copy()
    latest = None
    for year in sorted(years, reverse=True):
        url = board_url(year)
        saved = str(year) in previous
        try:
            published, posting = newest_post(fetch(url), year)
            if latest is None:
                verify_post(fetch(posting), published)
        except BoardNotPublished as error:
            if latest is None and saved:
                raise
            print(error)
            continue
        except CheckError as error:
            if latest is None:
                raise
            print(f"{'Retaining' if saved else 'Skipping'} archive {year}: {error}")
            continue

        boards[str(year)] = url
        source = sources.get(year, "previously verified catalog")
        print(f"Verified {year} board from {source}: {url}")
        if latest is None:
            latest = year
            print(f"Verified latest board {year} and daily price table dated {published}: {posting}")

    if latest is None:
        raise CheckError("No published price board passed verification")

    catalog = {
        "schemaVersion": 1,
        "checkedAt": started.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"),
        "latestYear": latest,
        "boards": dict(sorted(boards.items())),
    }
    temp_name = None
    try:
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=target.parent, delete=False) as output:
            temp_name = output.name
            json.dump(catalog, output, indent=2)
            output.write("\n")
        os.chmod(temp_name, 0o644)
        if not collection_allowed(now or utc_now()):
            return None
        os.replace(temp_name, target)
        temp_name = None
    finally:
        if temp_name is not None:
            Path(temp_name).unlink(missing_ok=True)
    return catalog


def main(*, now=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("catalog", type=Path, nargs="?", default=Path("price-boards.json"))
    parser.add_argument("--verify-public", action="store_true", help="compare the canonical raw response to the file")
    args = parser.parse_args()
    if not collection_allowed(now or utc_now()):
        print("Auction closed or outside 09:30–17:00 KST. Skipping search, refresh and public verification.")
        return
    try:
        if args.verify_public:
            if download(RAW_URL) != args.catalog.read_bytes():
                raise CheckError("Public raw catalog bytes differ from the committed catalog")
            print(f"Verified matching public raw catalog: {RAW_URL}")
        else:
            update_catalog(args.catalog, now=now)
    except CollectionClosed:
        print("Collection window ended. Stopping requests and discarding unfinished work.")
    except (CheckError, OSError) as error:
        parser.exit(status=1, message=f"Catalog check failed: {error}\n")


if __name__ == "__main__":
    main()
