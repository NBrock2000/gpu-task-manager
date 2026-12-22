"""Setting a Card's Power limit over HTTP: the power password, the 15-minute unlock,
and the guard against other sites posting to the page."""

import json
from dataclasses import replace
import threading
import time
import urllib.error
import urllib.request

import pytest
from test_server import FIXED, FixedReadingsSource

from gpu_task_manager.power import PowerLimitError
from gpu_task_manager.power_password import hash_power_password
from gpu_task_manager.server import make_server

PASSWORD = "let me in"
PASSWORD_HASH = hash_power_password(PASSWORD)


class FakeSetter:
    def __init__(self, error=None, boot_not_saved=None):
        self.calls = []
        self.error = error
        self.boot_not_saved = boot_not_saved

    def set_power_limit(self, card_index, watts):
        if self.error:
            raise PowerLimitError(self.error)
        self.calls.append((card_index, watts))
        return self.boot_not_saved


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


class Page:
    """One browser: keeps the cookie the server sets, like a real browser would."""

    def __init__(self, base):
        self.base = base
        self.cookie = None

    def request(self, method, path, body=None, headers=None):
        data = None if body is None else (body if isinstance(body, bytes) else json.dumps(body).encode())
        all_headers = {"Content-Type": "application/json", **(headers or {})}
        if self.cookie:
            all_headers["Cookie"] = self.cookie
        request = urllib.request.Request(self.base + path, data=data, method=method, headers=all_headers)
        try:
            with urllib.request.urlopen(request, timeout=5) as response:
                status, response_headers, raw = response.status, response.headers, response.read()
        except urllib.error.HTTPError as error:
            status, response_headers, raw = error.code, error.headers, error.read()
        set_cookie = response_headers.get("Set-Cookie")
        if set_cookie:
            self.cookie = set_cookie.split(";", 1)[0]
        return status, response_headers, json.loads(raw) if raw else None

    def set_limit(self, card, watts, password=None, headers=None):
        body = {"card": card, "watts": watts}
        if password is not None:
            body["password"] = password
        return self.request("POST", "/api/power-limit", body, headers)

    def unlock_status(self):
        return self.request("GET", "/api/power-unlock")[2]


@pytest.fixture
def start():
    servers = []

    def start(setter=None, password_hash=PASSWORD_HASH, clock=None, readings=FIXED, allowed_origins=()):
        setter = setter or FakeSetter()
        clock = clock or Clock()
        server = make_server(
            FixedReadingsSource(readings),
            host="127.0.0.1",
            port=0,
            clock=clock,
            sample_interval_seconds=3600,
            power_limit_setter=setter,
            power_password_hash=password_hash,
            allowed_origins=allowed_origins,
        )
        threading.Thread(target=server.serve_forever, daemon=True).start()
        servers.append(server)
        return Page(f"http://127.0.0.1:{server.server_address[1]}"), setter, clock

    yield start
    for server in servers:
        server.shutdown()
        server.server_close()


def test_correct_password_sets_the_power_limit(start):
    page, setter, _ = start()

    status, _, body = page.set_limit(0, 250, PASSWORD)

    assert status == 200
    assert setter.calls == [(0, 250)]
    assert body["power_limit_watts"] == 250
    assert body["unlocked"] is True
    assert body["boot_power_limit_saved"] is True
    assert body["boot_power_limit_problem"] is None


def test_the_page_hears_why_the_boot_power_limit_was_not_saved(start):
    reason = "Card 0 is now at 250 W, but its Boot power limit was not saved because the file does not exist."
    page, setter, _ = start(setter=FakeSetter(boot_not_saved=reason))

    status, _, body = page.set_limit(0, 250, PASSWORD)

    assert status == 200
    assert setter.calls == [(0, 250)]
    assert body["boot_power_limit_saved"] is False
    assert body["boot_power_limit_problem"] == reason


def test_missing_password_changes_nothing_and_says_why(start):
    page, setter, _ = start()

    status, _, body = page.set_limit(0, 250)

    assert status == 401
    assert setter.calls == []
    assert "power password" in body["error"]
    assert body["unlocked"] is False


def test_wrong_password_changes_nothing_and_says_why(start):
    page, setter, _ = start()

    status, headers, body = page.set_limit(0, 250, "guess")

    assert status == 401
    assert setter.calls == []
    assert "wrong" in body["error"].lower()
    assert headers.get("Set-Cookie") is None


def test_after_the_password_the_same_browser_needs_none_for_15_minutes(start):
    page, setter, clock = start()
    page.set_limit(0, 250, PASSWORD)

    clock.now += 14 * 60
    assert page.set_limit(0, 200)[0] == 200
    clock.now += 61
    status, _, body = page.set_limit(0, 190)

    assert status == 401
    assert setter.calls == [(0, 250), (0, 200)]
    assert body["unlocked"] is False


def test_the_unlock_belongs_to_that_browser_only(start):
    page, setter, _ = start()
    page.set_limit(0, 250, PASSWORD)

    other = Page(page.base)
    assert other.set_limit(0, 200)[0] == 401
    assert setter.calls == [(0, 250)]


def test_unlock_cookie_is_httponly_strict_and_lasts_15_minutes(start):
    page, _, _ = start()

    _, headers, _ = page.set_limit(0, 250, PASSWORD)

    cookie = headers["Set-Cookie"]
    assert "HttpOnly" in cookie
    assert "SameSite=Strict" in cookie
    assert "Max-Age=900" in cookie
    assert "Path=/" in cookie


def test_a_made_up_cookie_does_not_unlock(start):
    page, setter, _ = start()
    page.cookie = "power_unlock=not-a-real-token"

    assert page.set_limit(0, 250)[0] == 401
    assert setter.calls == []


def test_the_page_can_ask_whether_this_browser_is_unlocked(start):
    page, _, clock = start()
    assert page.unlock_status() == {"unlocked": False, "seconds_left": 0}

    page.set_limit(0, 250, PASSWORD)
    clock.now += 60

    assert page.unlock_status() == {"unlocked": True, "seconds_left": 840}


def test_viewing_needs_no_password(start):
    page, _, _ = start()

    status, _, body = page.request("GET", "/api/readings")

    assert status == 200
    assert body["cards"][0]["power_limit_watts"] == 180.0


@pytest.mark.parametrize("watts", [149, 301])
def test_watts_outside_the_cards_reported_range_are_refused(start, watts):
    page, setter, _ = start()

    status, _, body = page.set_limit(0, watts, PASSWORD)

    assert status == 422
    assert setter.calls == []
    assert "between 150 and 300 W" in body["error"]


def test_a_card_that_does_not_exist_is_refused(start):
    page, setter, _ = start()

    status, _, body = page.set_limit(3, 200, PASSWORD)

    assert status == 422
    assert setter.calls == []
    assert "Card 3" in body["error"]


@pytest.mark.parametrize(
    "body",
    [
        {"card": 0},
        {"watts": 200},
        {"card": "0", "watts": 200},
        {"card": 0, "watts": 200.5},
        {"card": 0, "watts": True},
        {"card": 0, "watts": 200, "password": 5},
        [0, 200],
    ],
)
def test_requests_that_are_not_a_card_and_whole_watts_are_refused(start, body):
    page, setter, _ = start()

    status, _, response = page.request("POST", "/api/power-limit", body)

    assert status == 400
    assert setter.calls == []
    assert response["error"]


def test_a_body_that_is_not_json_is_refused(start):
    page, setter, _ = start()

    status, _, _ = page.request("POST", "/api/power-limit", b"card=0&watts=200")

    assert status == 400
    assert setter.calls == []


def test_the_helpers_refusal_reaches_the_page(start):
    error = "nvidia-smi could not set Card 0's Power limit: Insufficient Permissions"
    page, _, _ = start(setter=FakeSetter(error=error))

    status, _, body = page.set_limit(0, 200, PASSWORD)

    assert status == 502
    assert "Insufficient Permissions" in body["error"]


def test_without_a_power_password_nothing_can_be_changed(start):
    page, setter, _ = start(password_hash=None)

    status, _, body = page.set_limit(0, 200, "")

    assert status == 503
    assert setter.calls == []
    assert "install.sh" in body["error"]


# Other sites a browser visits must not be able to change a Power limit.


def test_a_form_post_from_another_site_is_refused(start):
    page, setter, _ = start()

    status, _, _ = page.set_limit(0, 200, PASSWORD, headers={"Content-Type": "application/x-www-form-urlencoded"})

    assert status == 415
    assert setter.calls == []


def test_a_post_from_another_origin_is_refused_even_when_unlocked(start):
    page, setter, _ = start()
    page.set_limit(0, 250, PASSWORD)

    status, _, _ = page.set_limit(0, 200, headers={"Origin": "http://evil.example"})

    assert status == 403
    assert setter.calls == [(0, 250)]


def test_an_allowed_origin_still_cannot_change_a_power_limit(start):
    # allowed_origins lets other pages read readings and history, never change anything.
    page, setter, _ = start(allowed_origins=("http://llm-server:7070",))

    status, headers, _ = page.set_limit(0, 200, PASSWORD, headers={"Origin": "http://llm-server:7070"})

    assert status == 403
    assert setter.calls == []
    assert headers["Access-Control-Allow-Origin"] is None


def test_a_cross_site_fetch_is_refused(start):
    page, setter, _ = start()

    status, _, _ = page.set_limit(0, 200, PASSWORD, headers={"Sec-Fetch-Site": "cross-site"})

    assert status == 403
    assert setter.calls == []


def test_a_post_from_the_page_itself_is_allowed(start):
    page, setter, _ = start()
    origin = page.base

    status, _, _ = page.set_limit(0, 200, PASSWORD, headers={"Origin": origin, "Sec-Fetch-Site": "same-origin"})

    assert status == 200
    assert setter.calls == [(0, 200)]


def test_a_right_password_unlocks_even_when_the_watts_are_refused(start):
    page, setter, _ = start()

    status, _, body = page.set_limit(0, 400, PASSWORD)

    assert status == 422
    assert body["unlocked"] is True
    assert page.set_limit(0, 200)[0] == 200
    assert setter.calls == [(0, 200)]


def test_after_five_wrong_passwords_in_a_minute_password_attempts_stop_for_a_minute(start):
    page, setter, clock = start()
    for _ in range(5):
        assert page.set_limit(0, 250, "guess")[0] == 401
        clock.now += 5

    status, _, body = page.set_limit(0, 250, PASSWORD)

    assert status == 429
    assert body["error"] == "Too many wrong power passwords. Try again in 55 seconds."
    assert setter.calls == []
    clock.now += 55
    assert page.set_limit(0, 250, PASSWORD)[0] == 200
    assert setter.calls == [(0, 250)]


def test_wrong_passwords_spread_over_more_than_a_minute_are_not_throttled(start):
    page, _, clock = start()
    for _ in range(8):
        assert page.set_limit(0, 250, "guess")[0] == 401
        clock.now += 20

    assert page.set_limit(0, 250, PASSWORD)[0] == 200


def test_an_unlocked_browser_can_still_change_power_limits_while_guessing_is_throttled(start):
    owner, setter, _ = start()
    guesser = Page(owner.base)
    assert owner.set_limit(0, 200, PASSWORD)[0] == 200
    for _ in range(6):
        guesser.set_limit(0, 250, "guess")

    assert guesser.set_limit(0, 250, "guess")[0] == 429
    assert owner.set_limit(0, 210)[0] == 200
    assert setter.calls == [(0, 200), (0, 210)]


def test_many_wrong_passwords_at_once_are_checked_only_until_the_throttle_starts(start):
    # 1,000 parallel guesses would each take 16 MB of scrypt memory; checks run one at
    # a time, and once five are wrong the rest are refused without checking.
    page, _, _ = start()
    statuses = []

    def guess():
        statuses.append(Page(page.base).set_limit(0, 250, "guess")[0])

    guesses = [threading.Thread(target=guess) for _ in range(20)]
    for thread in guesses:
        thread.start()
    for thread in guesses:
        thread.join(timeout=10)

    assert sorted(statuses) == [401] * 5 + [429] * 15


class BootFileSetter:
    """Reads the Boot power limits, takes a moment, then writes them all back, like the helper."""

    def __init__(self):
        self.boot = {0: 180, 1: 180}

    def set_power_limit(self, card_index, watts):
        boot = dict(self.boot)
        time.sleep(0.2)
        boot[card_index] = watts
        self.boot = boot


def test_two_cards_changed_at_nearly_the_same_moment_both_keep_their_boot_power_limit(start):
    two_cards = replace(FIXED, cards=(FIXED.cards[0], replace(FIXED.cards[0], index=1)))
    first_tab, setter, _ = start(setter=BootFileSetter(), readings=two_cards)
    second_tab = Page(first_tab.base)
    for tab in (first_tab, second_tab):
        assert tab.set_limit(0, 180, PASSWORD)[0] == 200

    changes = [
        threading.Thread(target=first_tab.set_limit, args=(0, 250)),
        threading.Thread(target=second_tab.set_limit, args=(1, 200)),
    ]
    for change in changes:
        change.start()
    for change in changes:
        change.join(timeout=5)

    assert setter.boot == {0: 250, 1: 200}


@pytest.fixture
def start_read_only():
    servers = []

    def start(setter=None):
        setter = setter or FakeSetter()
        server = make_server(
            FixedReadingsSource(FIXED),
            host="127.0.0.1",
            port=0,
            clock=Clock(),
            sample_interval_seconds=3600,
            power_limit_setter=setter,
            power_password_hash=PASSWORD_HASH,
            read_only=True,
        )
        threading.Thread(target=server.serve_forever, daemon=True).start()
        servers.append(server)
        return Page(f"http://127.0.0.1:{server.server_address[1]}"), setter

    yield start
    for server in servers:
        server.shutdown()
        server.server_close()


def test_read_only_app_refuses_to_set_a_power_limit_even_with_the_right_password(start_read_only):
    page, setter = start_read_only()

    status, headers, body = page.set_limit(0, 250, PASSWORD)

    assert status == 403
    assert setter.calls == []
    assert "read-only" in body["error"]
    assert body["read_only"] is True
    assert headers.get("Set-Cookie") is None


def test_read_only_app_refuses_power_unlock(start_read_only):
    page, _ = start_read_only()

    status, _, body = page.request("GET", "/api/power-unlock")

    assert status == 403
    assert "read-only" in body["error"]
    assert body["read_only"] is True
    assert body["unlocked"] is False
