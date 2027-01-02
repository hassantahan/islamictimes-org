"""Browser checks for location selection. See the README for the optional setup."""

import json
import os
from tempfile import TemporaryDirectory
import unittest
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright

from webapp import create_app
from webapp.services.observances import cell_index


ORIGIN = "https://islamictimes.test"
POSITION = {"latitude": 48.858352, "longitude": 2.294477}
PREFERENCES = "islamic-times.preferences.v1"
RECENT = "islamic-times.recent-location.v1"


class LocationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        playwright = sync_playwright().start()
        cls.addClassCleanup(playwright.stop)
        cls.chromium = playwright.chromium
        cls.browser = cls.chromium.launch(channel=os.getenv("PLAYWRIGHT_CHANNEL"))
        cls.addClassCleanup(cls.browser.close)
        cls.client = create_app().test_client()

    def setUp(self):
        context = self.browser.new_context(geolocation=POSITION, permissions=["geolocation"])
        self.addCleanup(context.close)
        self.page = context.new_page()
        self.posts = []
        self.errors = []
        self.page.on("pageerror", lambda error: self.errors.append(str(error)))
        context.route("**/*", self.serve)

    def tearDown(self):
        self.assertEqual(self.errors, [])

    def serve(self, route):
        # Use the real Flask routes without starting a server or contacting map providers.
        request = route.request
        if not request.url.startswith(ORIGIN + "/"):
            return route.abort()
        path = request.url[len(ORIGIN):]
        if path == "/maps_index":
            return route.fulfill(json=[])
        if request.method == "POST":
            self.posts.append((path, request.post_data_json))
        response = self.client.open(path, method=request.method, data=request.post_data_buffer,
                                    content_type=request.headers.get("content-type"))
        route.fulfill(status=response.status_code, content_type=response.content_type, body=response.data)
        response.close()

    def test_device_drives_first_schedule_and_map_without_saving_precise_coordinates(self):
        self.page.goto(ORIGIN)
        expect(self.page.locator("#time-fajr")).not_to_have_text("—")
        expect(self.page.locator("#daily-heading-location")).to_have_text("Device location")
        self.assertEqual(self.posts[0][0], "/prayer_times")
        for _, payload in self.posts:
            self.assertEqual((payload["lat"], payload["lon"]), (48.858352, 2.294477))
        frame = self.page.locator("#daily-map-frame").get_attribute("src")
        self.assertIn("lat=48.86&lon=2.29", urlsplit(frame).fragment)
        self.page.click("#open-preferences")
        expect(self.page.locator("#preferences-enabled")).to_be_checked()
        self.page.select_option("#preference-clock", "12")
        saved = self.page.evaluate("key => localStorage.getItem(key)", PREFERENCES)
        self.assertEqual(json.loads(saved)["values"]["city"], "")
        self.assertNotIn("48.858352", saved)
        recent = self.page.evaluate("key => JSON.parse(localStorage.getItem(key))", RECENT)
        self.assertEqual((recent["lat"], recent["lon"]), (48.86, 2.29))
        self.assertNotIn("48.858352", self.page.evaluate("JSON.stringify(localStorage)"))

    def test_calendar_subscription_uses_device_cell(self):
        self.page.goto(ORIGIN + "/calendar")
        self.page.click("#subscribe-button")
        cell = cell_index(POSITION["latitude"], POSITION["longitude"])
        expect(self.page.locator("#subscribe-url")).to_have_value(f"{ORIGIN}/calendar/2027/sistani/{cell}.ics")

    def test_crescent_prefills_device_coordinates(self):
        self.page.goto(ORIGIN + "/visibilities")
        expect(self.page.locator("[data-latitude]")).to_have_value("48.858352")
        expect(self.page.locator("#month-select")).to_be_enabled()
        self.page.click("#visibility-form button[type=submit]")
        expect(self.page.locator("#visibility-status")).to_have_text("Device location")
        self.assertEqual(self.posts[0][0], "/vis_calc")
        self.assertEqual(self.posts[0][1]["lon"], 2.294477)

    def test_device_first_keeps_a_previously_saved_city_and_follows_travel(self):
        self.page.goto(ORIGIN + "/methodology")
        self.page.evaluate("""key => localStorage.setItem(key,
            JSON.stringify({version: 1, values: {city: 'london',
                daily: {name: 'JAFARI', fajrEndCity: 'london', fajr_fadilah_end_degrees: 10}}}))""", PREFERENCES)
        self.page.goto(ORIGIN)
        expect(self.page.locator("#time-fajr")).not_to_have_text("—")
        expect(self.page.locator("#daily-heading-location")).to_have_text("Device location")
        self.assertNotIn("fajr_fadilah_end_degrees", self.posts[0][1]["method"])
        self.page.context.set_geolocation({"latitude": -33.86, "longitude": 151.21})
        self.page.evaluate("""key => {
          const reading = JSON.parse(localStorage.getItem(key));
          reading.timestamp -= 301000;
          localStorage.setItem(key, JSON.stringify(reading));
        }""", RECENT)
        self.page.reload()
        expect(self.page.locator("#daily-heading-location")).to_have_text("Device location")
        expect(self.page.locator("#time-fajr")).not_to_have_text("—")
        self.assertEqual(self.posts[-1][1]["lat"], -33.86)

        self.page.context.clear_permissions()
        self.page.context.grant_permissions([], origin=ORIGIN)
        self.page.reload()
        expect(self.page.locator("#time-fajr")).not_to_have_text("—")
        expect(self.page.locator("#daily-heading-location")).to_have_text("London, United Kingdom")
        expect(self.page.locator("#location-message")).to_contain_text("saved city")
        self.assertIsNone(self.page.evaluate("key => localStorage.getItem(key)", RECENT))
        self.assertEqual(self.posts[-1][1]["method"]["fajr_fadilah_end_degrees"], 10)
        self.page.goto(ORIGIN + "/visibilities")
        expect(self.page.locator("[data-city]")).to_have_value("London, United Kingdom")

    def test_city_first_skips_device_lookup_and_survives_a_manual_override(self):
        self.page.goto(ORIGIN + "/methodology")
        self.page.evaluate("""key => localStorage.setItem(key,
            JSON.stringify({version: 1, values: {city: 'london'}}))""", PREFERENCES)
        self.page.add_init_script("""
            window.lookups = 0;
            const locate = navigator.geolocation.getCurrentPosition.bind(navigator.geolocation);
            navigator.geolocation.getCurrentPosition = (...args) => { window.lookups++; locate(...args); };
        """)
        self.page.goto(ORIGIN)
        expect(self.page.locator("#daily-heading-location")).to_have_text("Device location")
        self.page.click("#open-preferences")
        expect(self.page.locator("#preference-location-priority")).to_have_value("device")
        self.page.select_option("#preference-location-priority", "city")
        for path, selector in (("/calendar", "#location-name"), ("/visibilities", "[data-city]"),
                               ("/", "#daily-heading-location")):
            self.page.goto(ORIGIN + path)
            if path == "/visibilities":
                expect(self.page.locator(selector)).to_have_value("London, United Kingdom")
            else:
                expect(self.page.locator(selector)).to_have_text("London, United Kingdom")
            self.assertEqual(self.page.evaluate("window.lookups"), 0)
        self.page.click("#open-location")
        self.page.click("[data-geolocate]")
        expect(self.page.locator("[data-latitude]")).to_have_value("48.858352")
        self.page.click("#location-apply")
        expect(self.page.locator("#daily-heading-location")).to_have_text("Device location")
        self.page.reload()
        expect(self.page.locator("#daily-heading-location")).to_have_text("London, United Kingdom")
        self.page.click("#open-preferences")
        self.page.select_option("#preference-location-priority", "device")
        self.page.reload()
        expect(self.page.locator("#daily-heading-location")).to_have_text("Recent device location")
        self.assertEqual(self.page.evaluate("window.lookups"), 0)

    def test_city_first_without_a_city_and_clearing_saved_preferences(self):
        self.page.goto(ORIGIN + "/methodology")
        self.page.click("#open-preferences")
        priority = self.page.locator("#preference-location-priority")
        expect(priority).to_be_visible()
        self.page.select_option("#preference-location-priority", "city")
        self.page.goto(ORIGIN)
        expect(self.page.locator("#daily-heading-location")).to_have_text("Device location")
        self.page.click("#open-preferences")
        expect(priority).to_have_value("city")
        self.page.click("#clear-preferences")
        expect(priority).to_be_hidden()
        self.assertIsNone(self.page.evaluate("key => localStorage.getItem(key)", RECENT))
        self.page.reload()
        expect(self.page.locator("#daily-heading-location")).to_have_text("Device location")
        self.page.click("#open-preferences")
        expect(self.page.locator("#preferences-enabled")).not_to_be_checked()
        self.assertIsNone(self.page.evaluate("key => localStorage.getItem(key)", RECENT))
        self.page.check("#preferences-enabled")
        expect(priority).to_have_value("device")

    def test_denied_location_keeps_example_distinct_from_a_saved_city(self):
        self.page.context.clear_permissions()
        self.page.context.grant_permissions([], origin=ORIGIN)
        self.page.goto(ORIGIN)
        expect(self.page.locator("#daily-heading-location")).to_have_text("Toronto, Canada (default)")
        self.page.click("#open-preferences")
        self.page.check("#preferences-enabled")
        self.page.select_option("#daily-method", "ISNA")
        self.page.wait_for_function("""key => JSON.parse(localStorage.getItem(key))?.values.daily?.name === 'ISNA'""",
                                    arg=PREFERENCES)
        self.assertEqual(self.page.evaluate("key => JSON.parse(localStorage.getItem(key)).values.city", PREFERENCES), "")
        self.page.click("#preferences .dialog-close")
        self.page.click("#choose-location")
        self.page.fill("[data-city]", "Dubai")
        self.page.locator("[role=option]").first.click()
        self.page.click("#location-apply")
        expect(self.page.locator("#daily-heading-location")).to_have_text("Dubai, United Arab Emirates")
        expect(self.page.locator("#location-notice")).to_be_hidden()
        self.page.goto(ORIGIN + "/calendar")
        expect(self.page.locator("#location-name")).to_have_text("Dubai, United Arab Emirates")

    def test_unanswered_prompt_has_a_fallback_and_allows_retry(self):
        self.page.clock.install()
        self.page.add_init_script("navigator.geolocation.getCurrentPosition = ok => window.located = ok")
        self.page.goto(ORIGIN + "/calendar")
        self.page.wait_for_function("typeof window.located === 'function'")
        expect(self.page.locator("#subscribe-button")).to_be_hidden()
        self.page.clock.fast_forward(16000)
        expect(self.page.locator("#location-name")).to_have_text("Toronto, Canada (default)")
        self.page.click("#open-location")
        self.page.click("[data-geolocate]")
        self.page.evaluate("() => window.located({coords: {latitude: 37, longitude: -122}})")
        self.page.click("#location-form button[type=submit]")
        expect(self.page.locator("#location-name")).to_have_text("Device location")
        expect(self.page.locator("#location-notice")).to_be_hidden()

    def test_page_switches_and_new_tabs_skip_lookup_without_extending_expiry(self):
        self.page.goto(ORIGIN)
        expect(self.page.locator("#time-fajr")).not_to_have_text("—")
        reading = self.page.evaluate("key => localStorage.getItem(key)", RECENT)
        self.assertIsNotNone(reading)
        self.page.context.add_init_script("""
            window.lookups = [];
            const locate = navigator.geolocation.getCurrentPosition.bind(navigator.geolocation);
            navigator.geolocation.getCurrentPosition = (ok, fail, options) => {
                window.lookups.push(options.maximumAge);
                locate(ok, fail, options);
            };
        """)
        self.page.goto(ORIGIN + "/calendar")
        expect(self.page.locator("#location-name")).to_have_text("Recent device location")
        self.assertEqual(self.page.evaluate("window.lookups"), [])
        other = self.page.context.new_page()
        other.goto(ORIGIN + "/visibilities")
        expect(other.locator("[data-latitude]")).to_have_value("48.86")
        self.assertEqual(other.evaluate("window.lookups"), [])
        self.assertEqual(other.evaluate("key => localStorage.getItem(key)", RECENT), reading)
        self.page.context.set_geolocation({"latitude": 51.501234, "longitude": -0.121234})
        other.click("[data-geolocate]")
        expect(other.locator("[data-latitude]")).to_have_value("51.501234")
        self.assertEqual(other.evaluate("window.lookups"), [0])
        self.page.goto(ORIGIN)
        expect(self.page.locator("#time-fajr")).not_to_have_text("—")
        self.assertEqual(self.posts[-1][1]["lat"], 51.5)
        self.assertEqual(self.page.evaluate("window.lookups"), [])

    def return_with_old_location(self, path="/", age_seconds=6 * 86400):
        self.page.goto(ORIGIN + "/methodology")
        self.page.evaluate("""([key, age]) => localStorage.setItem(key, JSON.stringify({
            lat: 48.86, lon: 2.29, timestamp: Date.now() - age * 1000
        }))""", [RECENT, age_seconds])
        self.page.add_init_script("""
            navigator.geolocation.getCurrentPosition = (success, fail, options) => {
                window.lookup = {success, fail, options};
            };
        """)
        self.page.goto(ORIGIN + path)
        self.page.wait_for_function("!!window.lookup", timeout=5000)

    def finish_move(self):
        self.page.evaluate("""() => window.lookup.success({
            coords: {latitude: -33.868815, longitude: 151.209295}, timestamp: Date.now()
        })""")

    def test_six_day_reading_shows_prayers_before_background_update(self):
        self.return_with_old_location()
        expect(self.page.locator("#time-fajr")).not_to_have_text("—")
        expect(self.page.locator("#location-message")).to_contain_text("last known location")
        self.assertEqual(self.posts[0][1]["lat"], 48.86)
        self.assertEqual(self.page.evaluate("window.lookup.options.maximumAge"), 0)
        self.finish_move()
        expect(self.page.locator("#daily-heading-location")).to_have_text("Device location")
        expect(self.page.locator("#location-notice")).to_be_hidden()
        self.assertEqual(self.posts[-1][1]["lat"], -33.868815)
        self.assertIn("lat=-33.87&lon=151.21", self.page.locator("#daily-map-frame").get_attribute("src"))
        self.page.reload()
        expect(self.page.locator("#daily-heading-location")).to_have_text("Recent device location")
        self.assertFalse(self.page.evaluate("!!window.lookup"))

    def test_seven_day_reading_is_discarded_before_render(self):
        self.return_with_old_location(age_seconds=7 * 86400)
        self.assertIsNone(self.page.evaluate("key => localStorage.getItem(key)", RECENT))
        self.assertEqual(self.posts, [])
        self.finish_move()
        expect(self.page.locator("#time-fajr")).not_to_have_text("—")
        self.assertEqual(self.posts[0][1]["lat"], -33.868815)

    def test_failed_background_check_keeps_timestamp_without_renewing_it(self):
        self.return_with_old_location(age_seconds=301)
        expect(self.page.locator("#time-fajr")).not_to_have_text("—")
        reading = self.page.evaluate("key => localStorage.getItem(key)", RECENT)
        self.page.evaluate("() => window.lookup.fail({code: 3})")
        expect(self.page.locator("#location-notice")).to_be_visible()
        expect(self.page.locator("#daily-heading-location")).to_have_text("Last known location")
        self.assertEqual(self.page.evaluate("key => localStorage.getItem(key)", RECENT), reading)

    def test_background_check_in_same_cell_keeps_calendar_and_updates_prayer_position(self):
        regions = []
        self.page.on("request", lambda req: regions.append(req.url) if "/api/islamic-calendar/" in req.url else None)
        self.return_with_old_location("/calendar")
        expect(self.page.locator("#location-name")).to_have_text("Last known location")
        self.page.evaluate("coords => window.lookup.success({coords, timestamp: Date.now()})", POSITION)
        expect(self.page.locator("#location-name")).to_have_text("Device location")
        self.assertEqual(len(regions), 1)
        self.page.locator(".prayer-button").first.click()
        expect(self.page.locator(".prayer-list")).to_be_visible()
        self.assertEqual(self.posts[-1][1]["lat"], POSITION["latitude"])

    def test_background_move_updates_open_subscription_and_crescent_forecast(self):
        self.return_with_old_location("/calendar")
        self.page.click("#subscribe-button")
        url = self.page.locator("#subscribe-url")
        expect(url).to_have_value(f"{ORIGIN}/calendar/2027/sistani/{cell_index(48.86, 2.29)}.ics")
        self.finish_move()
        expect(url).to_have_value(f"{ORIGIN}/calendar/2027/sistani/{cell_index(-33.868815, 151.209295)}.ics")
        expect(self.page.locator("#location-notice")).to_be_hidden()
        self.return_with_old_location("/visibilities")
        expect(self.page.locator("#month-select")).to_be_enabled()
        self.page.click("#visibility-form button[type=submit]")
        expect(self.page.locator("#visibility-status")).to_have_text("Last known location")
        self.finish_move()
        expect(self.page.locator("#visibility-status")).to_have_text("Device location")
        self.assertEqual(self.posts[-1][1]["lat"], -33.868815)

    def test_background_check_respects_manual_city_and_clearing_settings(self):
        self.return_with_old_location()
        expect(self.page.locator("#time-fajr")).not_to_have_text("—")
        self.page.click("#open-location")
        self.page.fill("[data-city]", "Dubai")
        self.page.locator("[role=option]").first.click()
        self.page.click("#location-apply")
        expect(self.page.locator("#daily-heading-location")).to_have_text("Dubai, United Arab Emirates")
        self.finish_move()
        expect(self.page.locator("#daily-heading-location")).to_have_text("Dubai, United Arab Emirates")
        self.assertEqual(self.page.evaluate("key => JSON.parse(localStorage.getItem(key)).lat", RECENT), 48.86)
        self.return_with_old_location()
        self.page.click("#open-preferences")
        self.page.click("#clear-preferences")
        self.finish_move()
        self.assertIsNone(self.page.evaluate("key => localStorage.getItem(key)", RECENT))

    def test_cache_does_not_move_a_visitor_into_another_calendar_cell(self):
        self.page.context.set_geolocation({"latitude": 48.99991, "longitude": -1.00001})
        self.page.goto(ORIGIN + "/calendar")
        self.page.click("#subscribe-button")
        cell = cell_index(48.99991, -1.00001)
        expect(self.page.locator("#subscribe-url")).to_have_value(f"{ORIGIN}/calendar/2027/sistani/{cell}.ics")
        self.assertIsNone(self.page.evaluate("key => localStorage.getItem(key)", RECENT))

    def test_cache_requires_permission_check_and_does_not_override_manual_edits(self):
        self.page.goto(ORIGIN)
        expect(self.page.locator("#time-fajr")).not_to_have_text("—")
        self.page.add_init_script("""
            navigator.permissions.query = () => new Promise(resolve => window.answer = resolve);
            navigator.geolocation.getCurrentPosition = () => { window.lookup = true; };
        """)
        self.page.goto(ORIGIN + "/visibilities")
        self.page.wait_for_function("typeof window.answer === 'function'")
        self.page.fill("[data-city]", "Dubai")
        self.page.locator("[role=option]").first.click()
        self.page.evaluate("() => window.answer({state:'granted'})")
        expect(self.page.locator("[data-city]")).to_have_value("Dubai, United Arab Emirates")
        self.assertFalse(self.page.evaluate("!!window.lookup"))

    def test_storage_blocked_still_gets_device_location(self):
        self.page.add_init_script("""Object.defineProperty(window, 'localStorage', {
            get() { throw new DOMException('Blocked', 'SecurityError'); }
        });""")
        self.page.goto(ORIGIN)
        expect(self.page.locator("#time-fajr")).not_to_have_text("—")
        expect(self.page.locator("#daily-heading-location")).to_have_text("Device location")
        self.page.click("#open-preferences")
        expect(self.page.locator("#preferences-enabled")).not_to_be_checked()

    def test_preferences_and_recent_location_survive_browser_restart(self):
        def launch(profile):
            context = self.chromium.launch_persistent_context(
                profile, channel=os.getenv("PLAYWRIGHT_CHANNEL"), geolocation=POSITION, permissions=["geolocation"])
            context.route("**/*", self.serve)
            return context

        with TemporaryDirectory() as profile:
            with launch(profile) as first:
                page = first.new_page()
                page.goto(ORIGIN + "/calendar")
                expect(page.locator("#location-name")).to_have_text("Device location")
                page.click('[data-scholar="khamenei"]')
                page.click('button[data-basis="hijri"]')
                page.click('[data-view="year"]')
                page.click("#open-preferences")
                page.select_option("#preference-theme", "dark")
                page.select_option("#preference-clock", "12")
            with launch(profile) as second:
                page = second.new_page()
                page.add_init_script("navigator.geolocation.getCurrentPosition = () => { window.lookup = true; }")
                page.goto(ORIGIN + "/calendar")
                expect(page.locator("#location-name")).to_have_text("Recent device location")
                self.assertFalse(page.evaluate("!!window.lookup"))
                for selector in ('[data-scholar="khamenei"]', '[data-basis="hijri"]', '[data-view="year"]'):
                    expect(page.locator("button" + selector)).to_have_attribute("aria-pressed", "true")
                page.click("#open-preferences")
                expect(page.locator("#preference-theme")).to_have_value("dark")
                expect(page.locator("#preference-clock")).to_have_value("12")

    def test_late_device_result_cannot_replace_manual_coordinates(self):
        self.page.add_init_script("navigator.geolocation.getCurrentPosition = ok => window.located = ok")
        self.page.goto(ORIGIN)
        self.page.wait_for_function("typeof window.located === 'function'")
        self.assertEqual(self.posts, [])
        self.page.click("#choose-location")
        self.assertEqual(self.posts, [])
        self.page.click("[data-coordinate-details] summary")
        self.page.fill("[data-latitude]", "0")
        self.page.fill("[data-longitude]", "34")
        self.page.click("#location-apply")
        expect(self.page.locator("#daily-heading-location")).to_have_text("Custom coordinates")
        self.page.evaluate("() => window.located({coords: {latitude: 10, longitude: 20}})")
        self.page.click("#open-location")
        expect(self.page.locator("[data-latitude]")).to_have_value("0")
        self.assertFalse(any(payload["lat"] == 10 for _, payload in self.posts))
