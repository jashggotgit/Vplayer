"""Unit tests for vplayer.subtitles."""

import unittest

from vplayer.subtitles import SubtitleCue, cues_to_vtt, parse_subtitle_bytes


class TestSubtitles(unittest.TestCase):
    def test_srt_utf8_bom_and_formatting_and_xss_escape(self) -> None:
        raw = (
            b"\xef\xbb\xbf1\r\n"
            b"00:00:01,500 --> 00:00:04,200\r\n"
            b"<i>Hello</i> <script>alert(1)</script> world!\r\n\r\n"
            b"2\r\n"
            b"00:00:05,000 --> 00:00:07,500\r\n"
            b"{\\an8}Sign at the top\r\n"
        )
        res = parse_subtitle_bytes(raw, "episode.en.srt")
        self.assertEqual(res["format"], "srt")
        self.assertEqual(res["cue_count"], 2)

        c0, c1 = res["cues"]
        self.assertAlmostEqual(c0["start"], 1.5)
        self.assertAlmostEqual(c0["end"], 4.2)
        self.assertEqual(c0["align"], "bottom")
        self.assertIn("<i>Hello</i>", c0["text"])
        self.assertNotIn("<script>", c0["text"])
        self.assertIn("&lt;script&gt;", c0["text"])

        self.assertEqual(c1["align"], "top")
        self.assertEqual(c1["text"], "Sign at the top")

    def test_srt_cp1252_encoding(self) -> None:
        raw = "1\n00:00:01,000 --> 00:00:02,000\nCafé — naïve!\n".encode("cp1252")
        res = parse_subtitle_bytes(raw, "test.srt")
        self.assertEqual(res["cue_count"], 1)
        self.assertEqual(res["cues"][0]["text"], "Café — naïve!")

    def test_vtt_parsing(self) -> None:
        vtt = (
            "WEBVTT\n\n"
            "NOTE skip this comment\n\n"
            "00:02.500 --> 00:05.000 line:5%\n"
            "<v Speaker>Top line</v>\n"
        ).encode("utf-8")
        res = parse_subtitle_bytes(vtt, "subs.vtt")
        self.assertEqual(res["format"], "vtt")
        self.assertEqual(res["cue_count"], 1)
        self.assertAlmostEqual(res["cues"][0]["start"], 2.5)
        self.assertEqual(res["cues"][0]["align"], "top")
        self.assertEqual(res["cues"][0]["text"], "Top line")

    def test_ass_parsing_with_commas_and_overrides(self) -> None:
        ass = (
            "[Script Info]\nTitle: Test\n\n"
            "[Events]\n"
            "Format: Layer, Start, End, Style, Text\n"
            "Dialogue: 0,0:00:03.25,0:00:06.50,Default,{\\i1}Wait, what?{\\i0}\\NSecond line\n"
            "Dialogue: 0,0:00:07.00,0:00:09.00,Sign,{\\an8\\pos(320,40)}Chapter 1\n"
            "Dialogue: 0,0:00:01.00,0:00:02.00,Draw,{\\p1}m 0 0 l 10 10{\\p0}\n"
        ).encode("utf-8")
        res = parse_subtitle_bytes(ass, "anime.ass")
        self.assertEqual(res["format"], "ass")
        self.assertEqual(res["cue_count"], 2)
        c0, c1 = res["cues"]
        self.assertAlmostEqual(c0["start"], 3.25)
        self.assertAlmostEqual(c0["end"], 6.5)
        self.assertEqual(c0["text"], "<i>Wait, what?</i>\nSecond line")
        self.assertEqual(c1["align"], "top")
        self.assertEqual(c1["text"], "Chapter 1")

    def test_microdvd_sub_parsing(self) -> None:
        sub = b"{1}{1}25.000\n{25}{75}{Y:i}Line one|Line two\n"
        res = parse_subtitle_bytes(sub, "movie.sub")
        self.assertEqual(res["cue_count"], 1)
        c0 = res["cues"][0]
        self.assertAlmostEqual(c0["start"], 1.0)
        self.assertAlmostEqual(c0["end"], 3.0)
        self.assertEqual(c0["text"], "<i>Line one\nLine two</i>")

    def test_binary_vobsub_rejected_cleanly(self) -> None:
        with self.assertRaises(ValueError):
            parse_subtitle_bytes(b"\x00\x00\x01\xbaVOBSUB", "movie.sub")

    def test_cues_to_vtt_with_delay(self) -> None:
        vtt = cues_to_vtt([SubtitleCue(start=1.0, end=2.5, text="Hi", align="top")], delay_seconds=0.5)
        self.assertIn("WEBVTT", vtt)
        self.assertIn("00:00:01.500 --> 00:00:03.000 line:8%", vtt)
        self.assertIn("Hi", vtt)


if __name__ == "__main__":
    unittest.main()
