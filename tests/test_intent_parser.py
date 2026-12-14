"""Tests for multilingual (vi / en / ja) rule-based intent parser."""

import pytest
from app.voice.intent_parser import parse_intent_rule_based


@pytest.mark.parametrize(
    ("text", "expected_intent", "expected_lang", "expected_target", "expected_val"),
    [
        ("bật quạt giúp tôi", "turn_on_fan", "vi", "fan", True),
        ("tắt quạt đi", "turn_off_fan", "vi", "fan", False),
        ("bật đèn phòng lên", "turn_on_led", "vi", "led", True),
        ("tắt đèn nhé", "turn_off_led", "vi", "led", False),
        ("nhiệt độ phòng hiện tại bao nhiêu", "query_temperature", "vi", None, None),
        ("độ ẩm hôm nay thế nào", "query_humidity", "vi", None, None),
        ("cường độ ánh sáng là bao nhiêu", "query_light", "vi", None, None),
        ("kiểm tra trạng thái thiết bị", "query_device_status", "vi", "all", None),
        ("please turn on the fan", "turn_on_fan", "en", "fan", True),
        ("switch off the fan now", "turn_off_fan", "en", "fan", False),
        ("turn on the light", "turn_on_led", "en", "led", True),
        ("turn off the LED", "turn_off_led", "en", "led", False),
        ("what is the temperature", "query_temperature", "en", None, None),
        ("check humidity please", "query_humidity", "en", None, None),
        ("what is the device status", "query_device_status", "en", "all", None),
        ("扇風機をつけてください", "turn_on_fan", "ja", "fan", True),
        ("扇風機を消して", "turn_off_fan", "ja", "fan", False),
        ("電気をつけて", "turn_on_led", "ja", "led", True),
        ("照明を消してください", "turn_off_led", "ja", "led", False),
        ("今の温度を教えて", "query_temperature", "ja", None, None),
        ("湿度はどうですか", "query_humidity", "ja", None, None),
        ("デバイスの状態を確認", "query_device_status", "ja", "all", None),
    ],
)
def test_multilingual_commands(text, expected_intent, expected_lang, expected_target, expected_val):
    parsed = parse_intent_rule_based(text)
    assert parsed.valid is True
    assert parsed.intent == expected_intent
    assert parsed.language == expected_lang
    assert parsed.target == expected_target
    assert parsed.action_value == expected_val


def test_unknown_command_rejected():
    parsed = parse_intent_rule_based("hôm nay ăn gì nhỉ")
    assert parsed.valid is False
    assert parsed.intent == "unknown"
