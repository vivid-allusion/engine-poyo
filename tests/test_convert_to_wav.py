from engine_poyo.tasks import output_urls


def test_wav_url_is_a_take():
    assert output_urls({"files": [{"wav_url": "https://x/output.wav"}]}) == ["https://x/output.wav"]


def test_mp3_song_still_a_take():
    assert output_urls({"files": [{"audio_url": "https://x/a.mp3", "image_url": "https://x/c.png"}]}) == ["https://x/a.mp3"]
