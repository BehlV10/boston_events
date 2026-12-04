import unittest
from unittest.mock import patch
from bs4 import BeautifulSoup

import scrapers
import template


class TestCeramicsSales(unittest.TestCase):
    def test_market_classification(self):
        for title in [
            "Mudflat Holiday Pottery Sale",
            "Feet of Clay Holiday 2026 Show and Sale",
            "Ceramics Program Winter Show and Sale",
            "Ceramics Program Show and Sale",
            "Ceramics Show and Sale – Office for the Arts at Harvard",
            "Brookline Arts Center Holiday Ceramics Sale",
            "W20 Art Studios Ceramics Sale",
        ]:
            self.assertTrue(scrapers.is_market_or_festival(title), title)
            self.assertTrue(template.is_market({"name": title, "category": "art"}), title)

        # Ensure gallery/exhibition art shows still do not match
        for non_market in [
            "Contemporary Ceramics Exhibition",
            "Student Art Show",
            "Pottery Wheelthrowing Class",
        ]:
            self.assertFalse(scrapers.is_market_or_festival(non_market), non_market)
            self.assertFalse(template.is_market({"name": non_market, "category": "art"}), non_market)

    def test_scrape_mudflat_multiday(self):
        sales_html = """
        <html><body>
          <p>The Mudflat Holiday Sale is happening December 4-6, 2026</p>
          <a href="https://www.mudflat.org/event-details/mudflat-holiday-pottery-sale-2026-12-04-18-00">Details</a>
        </body></html>
        """
        detail_html = """
        <html><head>
        <script type="application/ld+json">
        {"@context":"https://schema.org","@type":"Event","name":"Mudflat Holiday Pottery Sale",
         "description":"Handmade clay pieces","startDate":"2026-12-04T18:00:00-05:00",
         "endDate":"2026-12-04T21:00:00-05:00"}
        </script></head><body>
          <p>Sale Hours:</p>
          <p>Friday, December 4, 6 pm - 9 pm</p>
          <p>Saturday &amp; Sunday, December 5 &amp; 6, 10 am - 6 pm</p>
        </body></html>
        """
        def fake_fetch(url, ua):
            return BeautifulSoup(detail_html if "event-details" in url else sales_html, "html.parser")

        with patch.object(scrapers, "fetch_soup", side_effect=fake_fetch):
            evs = scrapers.scrape_mudflat("https://www.mudflat.org/pottery-sales", scrapers.UA_CHROME)
        self.assertEqual(len(evs), 3)
        self.assertEqual(evs[0]["venue"], "Mudflat Studio")
        self.assertEqual(evs[0]["category"], "markets")
        self.assertEqual(evs[0]["date"], "2026-12-04T23:00:00+00:00")
        self.assertEqual(evs[1]["date"], "2026-12-05T15:00:00+00:00")

    def test_scrape_feet_of_clay_multiday_and_skip_station_st(self):
        foc_html = """
        <html><head><script type="application/ld+json">
        [
          {"@type":"Event","name":"Holiday 2026 Show and Sale",
           "description":"Opening Night Thursday, Dec 10th, 5pm - 10pm Monday - Friday: 12pm - 8pm Weekends: 10am - 6pm",
           "url":"https://feetofclaypottery.com/event/holiday-2026-show-and-sale/",
           "startDate":"2026-12-10T17:00:00-05:00","endDate":"2026-12-12T18:00:00-05:00"},
          {"@type":"Event","name":"Station Street Holiday Market 2026",
           "description":"Building wide market",
           "url":"https://feetofclaypottery.com/event/station-street-holiday-market-2026/",
           "startDate":"2026-12-11T17:00:00-05:00","endDate":"2026-12-12T17:00:00-05:00"}
        ]
        </script></head><body></body></html>
        """
        with patch.object(scrapers, "fetch_soup", return_value=BeautifulSoup(foc_html, "html.parser")):
            evs = scrapers.scrape_feet_of_clay("https://feetofclaypottery.com/events/", scrapers.UA_CHROME)
        self.assertEqual(len(evs), 3)
        self.assertEqual(evs[0]["name"], "Feet of Clay Holiday 2026 Show and Sale")
        self.assertEqual(evs[0]["date"], "2026-12-10T22:00:00+00:00")  # Thu 5pm
        self.assertEqual(evs[1]["date"], "2026-12-11T17:00:00+00:00")  # Fri 12pm
        self.assertEqual(evs[2]["date"], "2026-12-12T15:00:00+00:00")  # Sat 10am

    def test_scrape_brookline_arts_center(self):
        bac_html = """
        <html><body>
          <column-set>
            <column-unit>
              <span class="pop-up-title">Holiday Ceramics Sale</span>
              <span class="body-2"><b>Saturday &amp; Sunday, December 12–13, 2026</b>
              <b>10 AM–7 PM daily | Brookline Arts Center</b></span>
              <span class="body-new">Annual Holiday Ceramics Sale by faculty.</span>
            </column-unit>
          </column-set>
        </body></html>
        """
        with patch.object(scrapers, "fetch_soup", return_value=BeautifulSoup(bac_html, "html.parser")):
            evs = scrapers.scrape_brookline_arts_center("https://brooklineartscenter.org/upcoming-events", scrapers.UA_CHROME)
        self.assertEqual(len(evs), 2)
        self.assertEqual(evs[0]["name"], "Brookline Arts Center Holiday Ceramics Sale")
        self.assertEqual(evs[0]["category"], "markets")
        self.assertEqual(evs[0]["date"], "2026-12-12T15:00:00+00:00")
        self.assertEqual(evs[1]["date"], "2026-12-13T15:00:00+00:00")


if __name__ == "__main__":
    unittest.main()
