import os
import unittest
from unittest import mock

from config import Settings


class SettingsTests(unittest.TestCase):
    def test_key_from_environment(self):
        with mock.patch.dict(os.environ, {"GOOGLE_MAPS_API_KEY": " key "}, clear=True):
            settings = Settings.from_env()
        self.assertEqual(settings.google_maps_api_key, "key")
        self.assertNotIn("key", repr(settings).replace("google_maps_api_key", ""))

    def test_key_is_required(self):
        for env in ({}, {"GOOGLE_MAPS_API_KEY": " "}):
            with self.subTest(env=env), mock.patch.dict(os.environ, env, clear=True), self.assertRaises(RuntimeError):
                Settings.from_env()
