"""Pronunciation recordings carry an accent label only when the source names it (pure)."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def test_recordings_are_labelled_only_by_the_sources_accent_naming():
    from english_variants import classify_recordings, recording_accent
    assert recording_accent("https://x/abate-us.mp3") == "us" and recording_accent("https://x/abate-UK.mp3") == "uk"
    assert recording_accent("https://x/abate-au.mp3") is None and recording_accent("https://x/abate.mp3") is None
    r = classify_recordings(["", "https://x/a-au.mp3", "https://x/a-uk.mp3", "https://x/a2-uk.mp3", None])
    assert r == {"us_url": None, "uk_url": "https://x/a-uk.mp3", "url": "https://x/a-au.mp3"}
    # a legacy row that stored an unlabelled recording as us_url is re-labelled as accent unknown
    assert classify_recordings(["https://x/a.mp3", None, None]) == {"us_url": None, "uk_url": None,
                                                                    "url": "https://x/a.mp3"}
