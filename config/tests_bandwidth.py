from django.test import TestCase


class BandwidthTests(TestCase):
    def test_robots_txt(self):
        response = self.client.get("/robots.txt")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "User-agent: GPTBot")
        self.assertContains(response, "Disallow: /analytics/")

    def test_ai_crawler_gets_small_403(self):
        response = self.client.get("/", HTTP_USER_AGENT="Mozilla/5.0 (compatible; GPTBot/1.2; +https://openai.com/gptbot)")
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.content, b"")

    def test_ai_crawler_may_read_robots_txt(self):
        response = self.client.get("/robots.txt", HTTP_USER_AGENT="Mozilla/5.0 (compatible; GPTBot/1.2)")
        self.assertEqual(response.status_code, 200)

    def test_search_engines_and_link_previews_pass(self):
        for agent in [
            "Mozilla/5.0 (compatible; Googlebot/2.1; +http://www.google.com/bot.html)",
            "Twitterbot/1.0",
            "facebookexternalhit/1.1",
            "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) Safari Line/13.0",
        ]:
            response = self.client.get("/robots.txt", HTTP_USER_AGENT=agent)
            self.assertEqual(response.status_code, 200, agent)
            self.assertNotEqual(self.client.get("/", HTTP_USER_AGENT=agent).status_code, 403, agent)

    def test_pages_are_gzipped(self):
        response = self.client.get("/", HTTP_ACCEPT_ENCODING="gzip, br")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get("Content-Encoding"), "gzip")
