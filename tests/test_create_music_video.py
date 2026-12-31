from engine_poyo.tasks import output_urls


def test_video_url_is_a_take():
    assert output_urls({"files": [{"video_url": "https://x/clip.mp4"}]}) == ["https://x/clip.mp4"]
