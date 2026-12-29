from engine_poyo.keyframes import add_keyframes


def test_keyframes_spread_evenly_over_the_clip():
    payload = {"duration": 5, "keyframes": ["a", "b", "c"]}
    add_keyframes(payload)
    assert payload["keyframes"] == [
        {"image_url": "a", "frame_index": 0},
        {"image_url": "b", "frame_index": 60},
        {"image_url": "c", "frame_index": 120},
    ]


def test_one_keyframe_sits_on_frame_zero():
    payload = {"keyframes": ["a"]}
    add_keyframes(payload)
    assert payload["keyframes"] == [{"image_url": "a", "frame_index": 0}]
