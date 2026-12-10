import json
from pathlib import Path
import tempfile
import unittest

from launch import BUNDLES, DEFAULT_PLUGINS, configure_plugins


class ProfileUpgradeTest(unittest.TestCase):
    def test_upgrade_preserves_overrides_and_follows_moved_app(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            profile = root / "profile"
            profile.mkdir()
            resources = root / "Resources"
            for name in DEFAULT_PLUGINS:
                package = resources / "default-plugins/node_modules" / name
                package.mkdir(parents=True)
                (package / "package.json").write_text(json.dumps({"name": name}))
            patch = profile / "cordis.patch.yml"
            override = "- id: copylee-remote-control\n  disabled: true\n"
            patch.write_text(override)
            manifest = profile / "package.json"
            bundles = [*BUNDLES, "custom-bundle"]
            manifest.write_text(json.dumps({"dependencies": {"custom-bundle": "1.0.0"},
                                           "dsh": {"profile": {"bundles": bundles}, "custom": True}}))
            configure_plugins(profile, resources)
            config = json.loads(manifest.read_text())
            self.assertEqual(config["dsh"]["profile"]["bundles"], bundles + DEFAULT_PLUGINS)
            self.assertTrue(config["dsh"]["custom"])
            self.assertEqual(config["dependencies"]["custom-bundle"], "1.0.0")
            # A user disables a bundle after the first upgrade, then moves the app.
            config["dsh"]["profile"]["bundles"].remove(DEFAULT_PLUGINS[1])
            manifest.write_text(json.dumps(config))
            moved = resources.rename(root / "Moved Resources")
            configure_plugins(profile, moved)
            self.assertEqual(json.loads(manifest.read_text()), config)
            self.assertEqual(patch.read_text(), override)
            for name in DEFAULT_PLUGINS:
                self.assertEqual((profile / "node_modules" / name).resolve(strict=True),
                                 moved / "default-plugins/node_modules" / name)


if __name__ == "__main__":
    unittest.main()
