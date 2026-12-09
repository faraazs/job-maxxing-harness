import unittest

from watcher.notify import Batcher


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


class BatcherTest(unittest.TestCase):
    def setUp(self):
        self.clock, self.sent = Clock(), []
        self.b = Batcher("t", every_s=3600, send=lambda t, b, u: self.sent.append((t, b, u)) or True, clock=self.clock)

    def test_nothing_to_flush(self):
        self.assertFalse(self.b.flush())
        self.assertEqual(self.sent, [])

    def test_a_lone_note_goes_as_it_is(self):
        self.b.add("Applied: Acme", "FDE · fit 80", "https://x")
        self.assertTrue(self.b.flush())
        self.assertEqual(self.sent, [("Applied: Acme", "FDE · fit 80", "https://x")])

    def test_a_burst_is_one_push_an_hour(self):
        self.b.add("Applied: A", "one")
        self.b.flush()
        for i in range(20):
            self.b.add(f"Applied: C{i}", "role")
            self.clock.t += 60
            self.b.flush()
        self.assertEqual(len(self.sent), 1)
        self.clock.t = 3600
        self.b.flush()
        self.assertEqual(len(self.sent), 2)
        title, body, url = self.sent[1]
        self.assertEqual(title, "20 applications sent")
        self.assertIn("C0: role", body)
        self.assertIn("+12 more", body)
        self.assertIsNone(url)

    def test_other_notes_are_counted_apart(self):
        self.b.add("Applied: A", "x")
        self.b.add("Send limit reached", "y")
        self.b.flush()
        self.assertEqual(self.sent[0][0], "2 updates (1 applications sent)")




class WebhookTest(unittest.TestCase):
    def test_webhook_takes_the_place_of_ntfy(self):
        import json
        from watcher import notify
        sent = []
        ok = notify.push(None, "Applied: Acme", "Solutions Engineer", url="https://x.test/1",
                         post=lambda u, d, h: sent.append((u, json.loads(d))) or 200,
                         env={"ALERT_WEBHOOK_URL": "https://hooks.slack.com/services/T/B/C"})
        self.assertTrue(ok)
        self.assertEqual(sent[0][1], {"text": "*Applied: Acme*\nSolutions Engineer\nhttps://x.test/1"})

    def test_discord_gets_content(self):
        from watcher import notify
        p = notify.webhook_payload("https://discord.com/api/webhooks/1/x", "T", "B")
        self.assertEqual(p, {"content": "**T**\nB"})

if __name__ == "__main__":
    unittest.main()
