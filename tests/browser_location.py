"""Browser checks for location selection. See the README for the optional setup."""

import json
import os
import unittest
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright

from webapp import create_app
from webapp.services.observances import cell_index


ORIGIN = "https://islamictimes.test"
POSITION = {"latitude": 48.858352, "longitude": 2.294477}
PREFERENCES = "islamic-times.preferences.v1"


class LocationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        playwright = sync_playwright().start()
        cls.addClassCleanup(playwright.stop)
        cls.browser = playwright.chromium.launch(channel=os.getenv("PLAYWRIGHT_CHANNEL"))
        cls.addClassCleanup(cls.browser.close)
        cls.client = create_app().test_client()

    def setUp(self):
        self.page = self.browser.new_page(geolocation=POSITION, permissions=["geolocation"])
        self.addCleanup(self.page.close)
        self.posts = []
        self.errors = []
        self.page.on("pageerror", lambda error: self.errors.append(str(error)))
        self.page.route("**/*", self.serve)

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

    def test_device_drives_first_schedule_and_map_without_saving_coordinates(self):
        self.page.goto(ORIGIN)
        expect(self.page.locator("#time-fajr")).not_to_have_text("—")
        expect(self.page.locator("#daily-heading-location")).to_have_text("Device location")
        self.assertEqual(self.posts[0][0], "/prayer_times")
        for _, payload in self.posts:
            self.assertEqual((payload["lat"], payload["lon"]), (48.858352, 2.294477))
        frame = self.page.locator("#daily-map-frame").get_attribute("src")
        self.assertIn("lat=48.86&lon=2.29", urlsplit(frame).fragment)
        self.page.click("#open-preferences")
        self.page.check("#preferences-enabled")
        saved = self.page.evaluate("key => localStorage.getItem(key)", PREFERENCES)
        self.assertEqual(json.loads(saved)["values"]["city"], "")
        self.assertNotIn("48.858352", saved)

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
        self.page.reload()
        expect(self.page.locator("#time-fajr")).not_to_have_text("—")
        self.assertEqual(self.posts[-1][1]["lat"], -33.86)

        self.page.context.clear_permissions()
        self.page.context.grant_permissions([], origin=ORIGIN)
        self.page.reload()
        expect(self.page.locator("#time-fajr")).not_to_have_text("—")
        expect(self.page.locator("#daily-heading-location")).to_have_text("London, United Kingdom")
        expect(self.page.locator("#location-message")).to_contain_text("saved city")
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
        expect(self.page.locator("#daily-heading-location")).to_have_text("Device location")
        self.assertEqual(self.page.evaluate("window.lookups"), 1)

    def test_city_first_without_a_city_and_clearing_saved_preferences(self):
        self.page.goto(ORIGIN + "/methodology")
        self.page.click("#open-preferences")
        priority = self.page.locator("#preference-location-priority")
        expect(priority).to_be_hidden()
        self.page.check("#preferences-enabled")
        self.page.select_option("#preference-location-priority", "city")
        self.page.goto(ORIGIN)
        expect(self.page.locator("#daily-heading-location")).to_have_text("Device location")
        self.page.click("#open-preferences")
        expect(priority).to_have_value("city")
        self.page.click("#clear-preferences")
        expect(priority).to_be_hidden()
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
        self.page.wait_for_function("""key => JSON.parse(localStorage.getItem(key)).values.daily?.name === 'ISNA'""",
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
