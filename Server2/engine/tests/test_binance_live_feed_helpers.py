"""BinanceLiveFeed pure helpers + ref-count logic (no network I/O)."""

import asyncio
import sys
import unittest
from pathlib import Path

ENGINE_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = Path(__file__).resolve().parents[3]
for path in (str(REPO_ROOT), str(ENGINE_ROOT)):
    if path not in sys.path:
        sys.path.insert(0, path)

from live import binance_live_feed as feed  # noqa: E402


class HelperTests(unittest.TestCase):
    def test_stream_name(self):
        self.assertEqual(feed.stream_name("BTCUSDT", feed.CH_AGGTRADE), "btcusdt@aggTrade")
        self.assertEqual(feed.stream_name("ethusdt", feed.CH_KLINE_1M), "ethusdt@kline_1m")
        with self.assertRaises(ValueError):
            feed.stream_name("", feed.CH_AGGTRADE)

    def test_combined_stream_url(self):
        self.assertEqual(feed.WS_BASE, "wss://fstream.binance.com/market/stream")
        url = feed.combined_stream_url(["btcusdt@aggTrade", "btcusdt@kline_1m"])
        self.assertEqual(
            url,
            "wss://fstream.binance.com/market/stream?streams=btcusdt@aggTrade/btcusdt@kline_1m",
        )
        self.assertEqual(feed.combined_stream_url([]), feed.WS_BASE)
        self.assertEqual(
            feed.combined_stream_url(["btcusdt@aggTrade"], ws_base="wss://example/ws/"),
            "wss://example/ws?streams=btcusdt@aggTrade",
        )

    def test_parse_combined_message(self):
        raw = '{"stream":"btcusdt@aggTrade","data":{"p":"50000.0","q":"0.1"}}'
        parsed = feed.parse_combined_message(raw)
        self.assertIsNotNone(parsed)
        stream, symbol, channel, data = parsed
        self.assertEqual(symbol, "BTCUSDT")
        self.assertEqual(channel, "aggTrade")
        self.assertEqual(data["p"], "50000.0")

    def test_parse_combined_message_rejects_control(self):
        # Messages such as SUBSCRIBE acks / pongs -> None
        self.assertIsNone(feed.parse_combined_message('{"result":null,"id":1}'))
        self.assertIsNone(feed.parse_combined_message("not-json"))
        self.assertIsNone(feed.parse_combined_message('{"stream":"x","data":"y"}'))

    def test_event_type_for_channel(self):
        self.assertEqual(feed.event_type_for_channel(feed.CH_AGGTRADE), feed.EV_AGGTRADE)
        self.assertEqual(feed.event_type_for_channel(feed.CH_MARKPRICE), feed.EV_MARKPRICE)
        self.assertIsNone(feed.event_type_for_channel("depth20"))

    def test_is_kline_closed(self):
        self.assertTrue(feed.is_kline_closed({"k": {"x": True}}))
        self.assertFalse(feed.is_kline_closed({"k": {"x": False}}))
        self.assertFalse(feed.is_kline_closed({}))


class RefCountTests(unittest.TestCase):
    def _new_feed(self):
        # start() is not called -> _ws is None; subscribe only updates refcount + active_streams.
        return feed.BinanceLiveFeed()

    def test_refcount_lifecycle(self):
        async def run():
            f = self._new_feed()
            await f.subscribe("BTCUSDT", [feed.CH_AGGTRADE, feed.CH_KLINE_1M])
            await f.subscribe("BTCUSDT", [feed.CH_AGGTRADE])  # a 2nd session on the same stream
            self.assertEqual(f._refcounts[("BTCUSDT", feed.CH_AGGTRADE)], 2)
            self.assertIn("btcusdt@aggTrade", f._active_streams)

            # One session leaves -> still active (refcount 1).
            await f.unsubscribe("BTCUSDT", [feed.CH_AGGTRADE])
            self.assertEqual(f._refcounts[("BTCUSDT", feed.CH_AGGTRADE)], 1)
            self.assertIn("btcusdt@aggTrade", f._active_streams)

            # The last session leaves too -> the stream closes.
            await f.unsubscribe("BTCUSDT", [feed.CH_AGGTRADE])
            self.assertNotIn(("BTCUSDT", feed.CH_AGGTRADE), f._refcounts)
            self.assertNotIn("btcusdt@aggTrade", f._active_streams)
            # kline is still active
            self.assertIn("btcusdt@kline_1m", f._active_streams)

        asyncio.run(run())

    def test_shared_producer_two_symbols(self):
        async def run():
            f = self._new_feed()
            await f.subscribe("BTCUSDT", [feed.CH_AGGTRADE])
            await f.subscribe("ETHUSDT", [feed.CH_AGGTRADE])
            self.assertEqual(
                f._active_streams, {"btcusdt@aggTrade", "ethusdt@aggTrade"}
            )

        asyncio.run(run())


if __name__ == "__main__":
    unittest.main()
