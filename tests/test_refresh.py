from datetime import date, datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from urllib.parse import urlencode

from refresh import CheckError, main, update_catalog


HOME = "https://www.andongff.com/"
BOARD = HOME + "bbs/board.php?bo_table=price_"
ARCHIVES = {"2025": BOARD + "2025", "2026": BOARD + "2026"}
MISSING_BOARD = '<title>오류안내 페이지 | 안동청과합자회사</title><p>존재하지 않는 게시판입니다.</p>'
SEARCH = 'https://search.naver.com/search.naver?'


def search_url(query):
    return SEARCH + urlencode({"where": "web", "query": query})


def annual_search(year):
    return search_url(f"안동청과합자회사 {year}년 일일시세표")


def results(*links):
    return "".join(f'<a href="{link.replace("&", "&amp;")}">웹 검색 결과</a>' for link in links)


def menu(*years):
    links = "".join(
        f'<li><a href="/bbs/board.php?bo_table=price_{year}">{year}년 일일시세표</a></li>'
        for year in years
    )
    return f'<ul class="main-menu">{links}</ul>'


def title(year, day):
    return f"{year}년 1월 {day}일 (월) 일일시세표"


def board(year, day=4):
    return f"""
    <div id="bo_list">
      <div id="bo_list_total"><span>Total 1건</span>1 페이지</div>
      <table><caption>{year}년 일일시세표 목록</caption><tr><td class="td_subject">
        <a href="/bbs/board.php?bo_table=price_{year}&amp;wr_id=1">{title(year, day)}</a>
      </td></tr></table>
    </div>
    """


def post(year, day=4, table_content=None):
    if table_content is None:
        table_content = """
        <table><tr><td>품 목</td><td>품 종</td><td>최고가</td><td>최저가</td><td>평균단가</td></tr>
          <tr><td>사과</td><td>미얀마</td><td>25,000</td><td>1,000</td><td>7,000</td></tr>
        </table>
        """
    return f"""
    <article id="bo_v">
      <h2 id="bo_v_title"><span class="bo_v_tit">{title(year, day)}</span></h2>
      <div id="bo_v_con">{table_content}</div>
    </article>
    """


def fixture_get(pages):
    def get(url):
        content = pages.get(url, CheckError(f"Unexpected request: {url}"))
        if isinstance(content, Exception):
            raise content
        return content
    return get


class CatalogTest(TestCase):
    def setUp(self):
        self.enterContext(patch("refresh.CLOSED_SESSIONS", {date(2027, 1, d) for d in (1, 2, 3)}))
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.target = Path(temporary.name) / "price-boards.json"
        self.previous = (
            b'{"schemaVersion":1,"checkedAt":"2026-12-31T03:17:00Z","latestYear":2026,'
            b'"boards":{"2025":"https://www.andongff.com/bbs/board.php?bo_table=price_2025",'
            b'"2026":"https://www.andongff.com/bbs/board.php?bo_table=price_2026"}}\n'
        )
        self.target.write_bytes(self.previous)
        self.pages = {
            HOME: menu(2026, 2025, 2024),
            BOARD + "2025": board(2025),
            BOARD + "2026": board(2026),
            BOARD + "2026&wr_id=1": post(2026),
            search_url("안동농청과 시세"): results(HOME),
        }

    def refresh(self, year=2027):
        instant = datetime(year, 1, 4 if year == 2027 else 5, 0, 30, tzinfo=timezone.utc)
        self.pages.setdefault(annual_search(year), results())
        return update_catalog(self.target, now=instant, fetch=fixture_get(self.pages))

    def test_opening_second_for_collection_and_raw_verification(self):
        early = datetime.fromisoformat("2027-01-04T00:29:59Z")
        first = datetime.fromisoformat("2027-01-04T00:30:00Z")
        self.assertIsNone(update_catalog(self.target, now=early, fetch=self.fail))
        with patch("refresh.download", return_value=self.previous) as download, patch(
                "sys.argv", ["refresh.py", "--verify-public", str(self.target)]):
            main(now=early)
            download.assert_not_called()
            main(now=first)
            download.assert_called_once()
        self.assertEqual(self.target.read_bytes(), self.previous)

    def test_1700_kst_is_exclusive_for_manual_and_delayed_runs(self):
        last = datetime.fromisoformat("2027-01-04T07:59:59Z")
        with patch("refresh.download", return_value=self.previous) as download, patch(
                "sys.argv", ["refresh.py", "--verify-public", str(self.target)]):
            main(now=last)
            download.assert_called_once()
            download.reset_mock()
            for stamp in ("2027-01-04T08:00:00Z", "2027-01-04T14:59:59Z"):
                now = datetime.fromisoformat(stamp)
                self.assertIsNone(update_catalog(self.target, now=now, fetch=self.fail))
                main(now=now)
            download.assert_not_called()
        self.assertEqual(self.target.read_bytes(), self.previous)

    def test_inflight_search_does_not_start_another_request_after_1700(self):
        last = datetime.fromisoformat("2027-01-04T07:59:59Z")
        end = datetime.fromisoformat("2027-01-04T08:00:00Z")
        with patch("refresh.utc_now", return_value=last) as clock, patch(
                "refresh.build_opener") as opener, patch("sys.argv", ["refresh.py", str(self.target)]):
            def finish_late(*args):
                clock.return_value = end
                return results(HOME).encode()
            request = opener.return_value.open
            request.return_value.__enter__.return_value.read.side_effect = finish_late
            main()
            request.assert_called_once()
            self.assertEqual(request.call_args.kwargs["timeout"], 1)
        self.assertEqual(self.target.read_bytes(), self.previous)

    def test_cutoff_before_catalog_replace_keeps_old_bytes(self):
        last = datetime.fromisoformat("2027-01-04T07:59:59Z")
        end = datetime.fromisoformat("2027-01-04T08:00:00Z")
        self.pages[annual_search(2027)] = results()
        self.pages[BOARD + "2027"] = MISSING_BOARD
        with patch("refresh.utc_now", side_effect=[last, end]):
            self.assertIsNone(update_catalog(self.target, fetch=fixture_get(self.pages)))
        self.assertEqual(self.target.read_bytes(), self.previous)
        self.assertEqual(list(self.target.parent.iterdir()), [self.target])

    def test_closed_kst_no_search_price_or_public_reads(self):
        for stamp in ("2026-12-31T15:00:00Z", "2027-01-02T03:17:00Z",
                      "2027-01-03T14:59:59Z", "2027-01-10T11:30:00Z"):
            now = datetime.fromisoformat(stamp)
            update_catalog(self.target, now=now, fetch=lambda url: self.fail(url))
            with patch("refresh.download") as download, patch("sys.argv", [
                    "refresh.py", "--verify-public", str(self.target)]):
                main(now=now)
                download.assert_not_called()
            self.assertEqual(self.target.read_bytes(), self.previous)

    def test_missing_2027_uses_verified_2026(self):
        self.pages[BOARD + "2027"] = MISSING_BOARD
        self.assertEqual(
            self.refresh(),
            {"schemaVersion": 1, "checkedAt": "2027-01-04T00:30:00Z", "latestYear": 2026, "boards": ARCHIVES},
        )

    def test_2027_is_published_when_2026_archive_fails(self):
        self.pages.update({
            HOME: menu(2027, 2025),
            BOARD + "2026": CheckError("upstream failed"),
            BOARD + "2027": board(2027),
            BOARD + "2027&wr_id=1": post(2027),
        })
        result = self.refresh()
        self.assertEqual(result["latestYear"], 2027)
        self.assertEqual(result["boards"], {**ARCHIVES, "2027": BOARD + "2027"})

    def test_2028_discovered_before_menu_changes(self):
        self.pages[BOARD + "2028"] = board(2028)
        self.pages[BOARD + "2028&wr_id=1"] = post(2028)
        self.assertEqual(self.refresh(2028)["latestYear"], 2028)

    def test_future_boards_are_ignored_until_the_seoul_year_changes(self):
        self.pages[HOME] = menu(2028, 2026, 2025)
        self.pages[BOARD + "2028"] = board(2028)
        self.pages[BOARD + "2028&wr_id=1"] = post(2028)
        self.pages[BOARD + "2027"] = MISSING_BOARD
        self.assertEqual(self.refresh(2027)["latestYear"], 2026)

    def test_search_finds_board_before_menu_and_catalog(self):
        self.pages[annual_search(2027)] = results(
            "http://andongff.com/bbs/board.php?wr_id=3&bo_table=price_2027",
            BOARD + "2025&page=2",
        )
        self.pages[HOME] = CheckError("homepage unavailable")
        self.pages[BOARD + "2027"] = board(2027)
        self.pages[BOARD + "2027&wr_id=1"] = post(2027)
        self.assertEqual(self.refresh()["boards"], {**ARCHIVES, "2027": BOARD + "2027"})

    def test_wrong_market_and_impostors_do_not_enable_publication(self):
        self.pages[search_url("안동농청과 시세")] = results(
            "https://www.adnacf.co.kr/bbs/board.php?bo_table=price_2026",
            "https://www.andongff.com.evil.example/bbs/board.php?bo_table=price_2026",
            "https://evil.example@www.andongff.com/bbs/board.php?bo_table=price_2026",
            BOARD + "2026&bo_table=price_2027",
        )
        with self.assertRaises(CheckError):
            self.refresh(2026)
        self.assertEqual(self.target.read_bytes(), self.previous)

    def test_search_outage_preserves_publication_byte_for_byte(self):
        self.pages[search_url("안동농청과 시세")] = CheckError("search unavailable")
        self.pages[annual_search(2026)] = CheckError("search unavailable")
        with self.assertRaises(CheckError):
            self.refresh(2026)
        self.assertEqual(self.target.read_bytes(), self.previous)

    def test_second_query_recovers_from_first_query_failure(self):
        self.pages[search_url("안동농청과 시세")] = CheckError("search unavailable")
        self.pages[annual_search(2026)] = results(BOARD + "2026")
        self.assertEqual(self.refresh(2026)["boards"], ARCHIVES)

    def test_city_directory_result_can_lead_to_official_menu(self):
        directory = "https://www.andong.go.kr/agritec/contents.do?mId=0800000000"
        self.pages[search_url("안동농청과 시세")] = results(directory)
        self.pages[directory] = results("http://www.adnacf.co.kr", "http://www.andongff.com")
        self.assertEqual(self.refresh(2026)["boards"], ARCHIVES)

    def test_current_latest_failure_leaves_previous_catalog_byte_for_byte(self):
        self.pages[BOARD + "2027"] = MISSING_BOARD
        self.pages[BOARD + "2026"] = CheckError("upstream failed")
        with self.assertRaises(CheckError):
            self.refresh()
        self.assertEqual(self.target.read_bytes(), self.previous)

    def test_latest_post_with_no_price_data_leaves_previous_catalog(self):
        self.pages[BOARD + "2027"] = board(2027)
        self.pages[BOARD + "2027&wr_id=1"] = post(
            2027, table_content="<table><tr><td>최고가 최저가 평균가</td></tr></table>"
        )
        with self.assertRaises(CheckError):
            self.refresh()
        self.assertEqual(self.target.read_bytes(), self.previous)

    def test_offsite_post_link_cannot_satisfy_list_smoke(self):
        self.pages[BOARD + "2027"] = board(2027).replace(
            'href="/bbs/', 'href="https://www.andongff.com.evil.example/bbs/'
        )
        with self.assertRaises(CheckError):
            self.refresh()
        self.assertEqual(self.target.read_bytes(), self.previous)

    def test_invalid_calendar_date_cannot_satisfy_list_smoke(self):
        self.pages[BOARD + "2027"] = board(2027, 32)
        with self.assertRaises(CheckError):
            self.refresh()

    def test_an_unverified_newer_candidate_cannot_refresh_the_timestamp(self):
        self.pages[BOARD + "2027"] = CheckError("unexpected upstream response")
        with self.assertRaises(CheckError):
            self.refresh()
        self.assertEqual(self.target.read_bytes(), self.previous)

    def test_a_genuine_empty_2027_board_does_not_replace_2026(self):
        self.pages[BOARD + "2027"] = """
        <div id="bo_list">
          <div id="bo_list_total"><span>Total 0건</span>1 페이지</div>
          <table><caption>2027년 일일시세표 목록</caption>
            <tr><td class="empty_table">게시물이 없습니다.</td></tr>
          </table>
        </div>
        """
        self.assertEqual(self.refresh()["latestYear"], 2026)
