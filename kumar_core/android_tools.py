"""Safe bridge from Gemini tool calls to Jarviss Android action payloads."""

import re
from urllib.parse import quote, urlparse

from .contracts import RiskLevel, ToolSpec
from .registry import ToolRegistry

MESSENGER_APPS = {"WhatsApp", "Telegram", "Viber"}


def _text(value: str, field: str, limit: int) -> str:
    if not isinstance(value, str):
        raise ValueError(f"{field}_must_be_text")
    value = value.strip()
    if not value or len(value) > limit:
        raise ValueError(f"{field}_is_invalid")
    return value


def _safe_press_target(text: str, risky_click: re.Pattern) -> dict[str, str]:
    value = _text(text, "text", 100)
    if value.startswith("@ui:") and not re.fullmatch(r"@ui:[0-9a-f]{16}", value):
        raise ValueError("invalid_ui_reference")
    if risky_click.search(value):
        raise ValueError("risky_long_press_target_is_not_allowed")
    return {"type": "long_press", "text": value}


def _target(contact: str = "", phone: str = "", username: str = "") -> dict[str, str]:
    values = {}
    if contact:
        values["contact"] = _text(contact, "contact", 80)
    if phone:
        phone = _text(phone, "phone", 32)
        phone = re.sub(r"[\s()\-]", "", phone)
        if not re.fullmatch(r"\+?[0-9]{5,15}", phone):
            raise ValueError("phone_is_invalid")
        values["phone"] = phone
    if username:
        values["username"] = _text(username, "username", 64).removeprefix("@")
    if not values:
        raise ValueError("contact_phone_or_username_required")
    return values


def _messenger(app: str) -> str:
    value = _text(app, "app", 20)
    names = {name.casefold(): name for name in MESSENGER_APPS}
    names.update({"телеграм": "Telegram", "телеграмм": "Telegram", "телега": "Telegram",
                  "ватсап": "WhatsApp", "вотсап": "WhatsApp", "вацап": "WhatsApp", "вайбер": "Viber"})
    canonical = names.get(value.casefold())
    if canonical is None:
        raise ValueError("unsupported_messenger")
    return canonical


def build_android_tool_registry() -> ToolRegistry:
    """Register only actions that cannot send messages or initiate calls by themselves."""
    registry = ToolRegistry()

    registry.register(
        ToolSpec("open_app", "Open an installed Android app", ("name",), ("name",)),
        lambda name: {"type": "open_app", "name": _text(name, "name", 80)},
    )

    def open_dialer(contact="", number=""):
        target = _target(contact=contact, phone=number)
        if "phone" in target:
            target["number"] = target.pop("phone")
        return {"type": "call", **target}

    registry.register(
        ToolSpec("open_dialer", "Open the Android dialer; the user places the call", (), ("contact", "number")),
        open_dialer,
    )

    def open_chat(app, contact="", phone="", username=""):
        return {"type": "open_chat", "app": _messenger(app), **_target(contact, phone, username)}

    registry.register(
        ToolSpec("open_chat", "Open a chat without sending anything", ("app",), ("app", "contact", "phone", "username")),
        open_chat,
    )

    def open_chat_for_call(app, contact="", phone="", username=""):
        return {"type": "messenger_call", "app": _messenger(app), **_target(contact, phone, username)}

    registry.register(
        ToolSpec("open_chat_for_call", "Open a messenger chat; the user starts the call", ("app",), ("app", "contact", "phone", "username")),
        open_chat_for_call,
    )

    def prepare_message(app, text, contact="", phone="", username=""):
        message = _text(text, "text", 1000)
        return {
            "type": "messenger_message",
            "app": _messenger(app),
            **_target(contact, phone, username),
            "text": message,
        }

    registry.register(
        ToolSpec(
            "prepare_message",
            "Prepare a draft in a messenger; the user reviews and sends it manually",
            ("app", "text"),
            ("app", "contact", "phone", "username", "text"),
        ),
        prepare_message,
    )

    def prepare_sms(to, text):
        return {
            "type": "sms",
            "to": _text(to, "to", 80),
            "text": _text(text, "text", 1000),
        }

    registry.register(
        ToolSpec("prepare_sms", "Open an SMS draft; the user sends it manually", ("to", "text"), ("to", "text")),
        prepare_sms,
    )

    def set_alarm(hour, minute, label=""):
        if type(hour) is not int or hour not in range(24):
            raise ValueError("hour_is_invalid")
        if type(minute) is not int or minute not in range(60):
            raise ValueError("minute_is_invalid")
        result = {"type": "alarm", "hour": hour, "minute": minute}
        if label:
            result["label"] = _text(label, "label", 100)
        return result

    registry.register(
        ToolSpec("set_alarm", "Create an Android alarm", ("hour", "minute"), ("hour", "minute", "label")),
        set_alarm,
    )

    def set_timer(seconds):
        if type(seconds) is not int or seconds not in range(1, 86401):
            raise ValueError("seconds_is_invalid")
        return {"type": "timer", "seconds": seconds}

    registry.register(
        ToolSpec("set_timer", "Start an Android timer", ("seconds",), ("seconds",)),
        set_timer,
    )

    def media(command):
        command = _text(command, "command", 16)
        if command not in {"play", "pause", "play_pause", "next", "previous"}:
            raise ValueError("media_command_is_invalid")
        return {"type": "media", "command": command}

    registry.register(
        ToolSpec("media", "Control the current media player", ("command",), ("command",)),
        media,
    )

    def volume(dir="", percent=None, delta=None):
        result = {"type": "volume"}
        if percent is not None:
            if type(percent) is not int or percent not in range(101):
                raise ValueError("volume_percent_is_invalid")
            result["percent"] = percent
        elif delta is not None:
            if type(delta) is not int or delta not in range(-100, 101):
                raise ValueError("volume_delta_is_invalid")
            result["delta"] = delta
        elif dir in {"up", "down"}:
            result["dir"] = dir
        else:
            raise ValueError("volume_change_is_required")
        return result

    registry.register(
        ToolSpec("volume", "Adjust media volume", (), ("dir", "percent", "delta")),
        volume,
    )

    def flashlight(on=True):
        if type(on) is not bool:
            raise ValueError("flashlight_state_is_invalid")
        return {"type": "flashlight", "on": on}

    registry.register(
        ToolSpec("flashlight", "Toggle the flashlight", (), ("on",)),
        flashlight,
    )

    for name, description, android_type in (
        ("lock_screen", "Lock the Android screen", "lock_screen"),
        ("power_menu", "Open the Android power menu", "power_menu"),
        ("back", "Navigate back", "back"),
        ("home", "Go to the Android home screen", "home"),
        ("recents", "Open recent Android apps", "recents"),
        ("notifications", "Open the notification shade", "notifications"),
    ):
        registry.register(
            ToolSpec(name, description),
            lambda android_type=android_type: {"type": android_type},
        )

    def open_url(url):
        value = _text(url, "url", 2048)
        parsed = urlparse(value)
        if parsed.scheme != "https" or not parsed.hostname:
            raise ValueError("https_url_required")
        return {"type": "open_url", "url": value}

    registry.register(
        ToolSpec("open_url", "Open a secure HTTPS link", ("url",), ("url",)),
        open_url,
    )

    def youtube_search(query):
        value = _text(query, "query", 200)
        return {"type": "open_url", "url": "https://www.youtube.com/results?search_query=" + quote(value, safe="")}

    registry.register(
        ToolSpec(
            "youtube_search",
            "Open YouTube search results for a song, artist or video (use for 'play/включи music/video X on YouTube'; the user taps the result)",
            ("query",),
            ("query",),
        ),
        youtube_search,
    )

    def play_music(query, app=""):
        action = {"type": "play_music", "query": _text(query, "query", 200)}
        if isinstance(app, str) and app.strip():
            action["app"] = _text(app, "app", 40)
        return action

    registry.register(
        ToolSpec(
            "play_music",
            "Open search results for a song or artist in a selected music app. app is optional: spotify, youtube music, soundcloud, yandex music or youtube. Use for 'включи музыку/трек X [в приложении]'; the user chooses the track and starts playback",
            ("query",),
            ("query", "app"),
        ),
        play_music,
    )

    registry.register(
        ToolSpec("search", "Search the web in Google", ("query",), ("query",)),
        lambda query: {"type": "search", "query": _text(query, "query", 200)},
    )

    settings_targets = {
        "internet", "wifi", "bluetooth", "nfc", "volume", "display",
        "location", "battery", "privacy", "security", "sound", "apps",
    }

    def settings_panel(target):
        value = _text(target, "target", 32).lower()
        if value not in settings_targets:
            raise ValueError("settings_target_is_invalid")
        return {"type": "settings_panel", "target": value}

    registry.register(
        ToolSpec(
            "settings_panel",
            "Open Android settings panel: internet, wifi, bluetooth, nfc, volume, display, location, battery, privacy, security, sound or apps. User changes the setting manually.",
            ("target",), ("target",),
        ),
        settings_panel,
    )

    registry.register(
        ToolSpec(
            "app_info",
            "Open Android system settings for an installed app (permissions, storage, notifications). Does not change settings by itself.",
            ("name",), ("name",),
        ),
        lambda name: {"type": "app_info", "name": _text(name, "name", 80)},
    )

    registry.register(
        ToolSpec(
            "maps_search",
            "Search a place or address in the installed maps app. Opens results; user chooses destination or navigation.",
            ("query",), ("query",),
        ),
        lambda query: {"type": "maps_search", "query": _text(query, "query", 200)},
    )

    registry.register(
        ToolSpec(
            "share_text",
            "Open Android Sharesheet with prepared text. User chooses the app and recipient and confirms sending manually.",
            ("text",), ("text", "subject"), RiskLevel.MEDIUM,
        ),
        lambda text, subject="": {
            "type": "share_text",
            "text": _text(text, "text", 2000),
            **({"subject": _text(subject, "subject", 120)} if subject else {}),
        },
    )

    # On-screen actions work only with screen context enabled on the phone. The phone blocks banking apps,
    # password fields and pressing Enter in messengers; sending/paying/deleting targets are refused here too.
    risky_click = re.compile(
        r"отправ|send|оплат|pay|перевод|перевест|transfer|удал|delete|купить|buy|заказать|подтверд|confirm|парол|password|позвон|вызов|звонок|videocall|video call|voice call|\bcall\b|zadzwoń",
        re.IGNORECASE,
    )

    def click(text):
        value = _text(text, "text", 100)
        if value.startswith("@ui:") and not re.fullmatch(r"@ui:[0-9a-f]{16}", value):
            raise ValueError("invalid_ui_reference")
        if risky_click.search(value):
            raise ValueError("risky_click_target_is_not_allowed")
        return {"type": "click", "text": value}

    registry.register(
        ToolSpec(
            "click",
            "Tap by exact visible text or a current @ui: reference from the screen snapshot (the phone revalidates the live label and reference). Never for sending, paying, deleting or confirming",
            ("text",),
            ("text",),
            RiskLevel.MEDIUM,
        ),
        click,
    )

    registry.register(
        ToolSpec(
            "long_press",
            "Long-press a visible element by exact visible text or a current @ui: reference; phone revalidates it. Never for destructive or confirmation controls.",
            ("text",), ("text",), RiskLevel.MEDIUM,
        ),
        lambda text: _safe_press_target(text, risky_click),
    )

    def swipe(dir):
        direction = _text(dir, "dir", 8).lower()
        if direction not in {"up", "down", "left", "right"}:
            raise ValueError("swipe_direction_is_invalid")
        return {"type": "swipe", "dir": direction}

    registry.register(
        ToolSpec("swipe", "Swipe the current screen up, down, left or right", ("dir",), ("dir",)),
        swipe,
    )

    registry.register(
        ToolSpec(
            "type",
            "Type text into the focused or first editable field (search boxes etc). Never passwords, card data or secrets",
            ("text",),
            ("text",),
            RiskLevel.MEDIUM,
        ),
        lambda text: {"type": "type", "text": _text(text, "text", 500)},
    )

    registry.register(
        ToolSpec(
            "enter",
            "Press Enter/Search in the focused field (blocked in messengers: messages are never sent automatically)",
            (),
            (),
            RiskLevel.MEDIUM,
        ),
        lambda: {"type": "enter"},
    )

    def scroll(dir):
        if dir not in {"up", "down"}:
            raise ValueError("scroll_direction_is_invalid")
        return {"type": "scroll", "dir": dir}

    registry.register(
        ToolSpec("scroll", "Scroll the current screen", ("dir",), ("dir",)),
        scroll,
    )

    def wait(ms):
        if type(ms) is not int or ms not in range(100, 5001):
            raise ValueError("wait_duration_is_invalid")
        return {"type": "wait", "ms": ms}

    registry.register(
        ToolSpec("wait", "Wait briefly before the next step", ("ms",), ("ms",)),
        wait,
    )

    return registry
