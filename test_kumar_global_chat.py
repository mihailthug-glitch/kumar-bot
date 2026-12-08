"""Tests for the single shared Kumar CHAT conversation."""
import kumar_messenger


class FakeBackend:
    def __init__(self):
        self.data = {}

    def get_global_data(self):
        return self.data

    def get_user_economy(self, uid):
        return {}


def test_global_chat_is_one_shared_room_and_attaches_all_accounts():
    backend = FakeBackend()
    first = kumar_messenger.ensure_global_chat(backend, [-11, -12])
    second = kumar_messenger.ensure_global_chat(backend, [-11, -12, -13])

    root = kumar_messenger.root(backend)
    assert first["id"] == kumar_messenger.GLOBAL_CHAT_ID
    assert second["id"] == first["id"]
    assert root["conversations"][first["id"]]["type"] == "global"
    assert set(root["members"][first["id"]]) == {"-11", "-12", "-13"}
    assert first["id"] in root["user_index"]["-11"]
    assert first["id"] in root["user_index"]["-13"]


def test_kumar_announcement_is_server_authored():
    backend = FakeBackend()
    kumar_messenger.ensure_global_chat(backend, [-21, -22])

    result = kumar_messenger.send_system_message(backend, "Проверка Kumar CHAT")
    packed = kumar_messenger._pack_message(backend, result["message"], -21)

    assert packed["text"] == "Проверка Kumar CHAT"
    assert packed["author"]["name"] == "KUMAR"
    assert packed["author"]["system"] is True
    assert packed["author"]["id"] == 0


def test_empty_announcement_is_rejected():
    backend = FakeBackend()
    kumar_messenger.ensure_global_chat(backend, [-31])
    try:
        kumar_messenger.send_system_message(backend, "   ")
    except Exception as exc:
        assert "пустым" in str(exc).lower()
    else:
        raise AssertionError("empty system announcement must be rejected")
