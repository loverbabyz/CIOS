import json
from pathlib import Path
import tempfile
import unittest

from launch import BUNDLES, DEFAULT_PLUGINS, LEGACY_PATCH, PLUGIN, configure_plugins


class ProfileUpgradeTest(unittest.TestCase):
    def test_v1_registration_migrates_once_and_preserves_custom_patch(self):
        for custom in (False, True):
            with self.subTest(custom=custom), tempfile.TemporaryDirectory() as temp:
                root = Path(temp).resolve()
                profile = root / "profile"
                old = profile / "node_modules" / PLUGIN
                old.mkdir(parents=True)
                (old / "local.json").write_text("{}")
                resources = root / "Resources"
                for name in DEFAULT_PLUGINS:
                    pkg = resources / "default-plugins/node_modules" / name
                    pkg.mkdir(parents=True)
                    (pkg / "package.json").write_text("{}")
                manifest = profile / "package.json"
                manifest.write_text(json.dumps({"dependencies": {}, "dsh": {
                    "ciosDefaultPlugins": 1, "profile": {"bundles": BUNDLES}}}))
                patch = profile / "cordis.patch.yml"
                previous = "- id: cios-workbench\n  disabled: true\n" if custom else json.dumps(LEGACY_PATCH)
                patch.write_text(previous)
                self.assertEqual(configure_plugins(profile, resources)["managed"], not custom)
                self.assertEqual(configure_plugins(profile, resources)["managed"], not custom)
                self.assertTrue((profile / ".cios-workbench-0.1/local.json").is_file())
                self.assertTrue(old.is_symlink())
                bundles = json.loads(manifest.read_text())["dsh"]["profile"]["bundles"]
                self.assertEqual(bundles.count(PLUGIN), 0 if custom else 1)
                if custom:
                    self.assertEqual(patch.read_text(), previous)
                else:
                    self.assertEqual(json.loads(patch.read_text()), [])
                    config = json.loads(manifest.read_text())
                    config["dsh"]["profile"]["bundles"].remove(PLUGIN)
                    manifest.write_text(json.dumps(config))
                    self.assertFalse(configure_plugins(profile, resources)["workbench"])

    def test_upgrade_registers_new_bundles_once_and_respects_existing_choices(self):
        for revision in (3, 4):
            with self.subTest(revision=revision), tempfile.TemporaryDirectory() as temp:
                self.check_profile_upgrade(Path(temp), revision)

    def check_profile_upgrade(self, root, revision):
        profile = root / "profile"
        profile.mkdir()
        resources = root / "Resources"
        for name in DEFAULT_PLUGINS:
            pkg = resources / "default-plugins/node_modules" / name
            pkg.mkdir(parents=True)
            (pkg / "package.json").write_text("{}")
        manifest = profile / "package.json"
        deps = {name: f"link:.cios-defaults/{name}" for name, since in DEFAULT_PLUGINS.items() if since <= revision}
        previous = {"dsh": {"ciosDefaultPlugins": revision, "profile": {"bundles": BUNDLES.copy()}}, "dependencies": deps}
        manifest.write_text(json.dumps(previous))
        configure_plugins(profile, resources)
        upgraded = json.loads(manifest.read_text())
        new = [name for name, since in DEFAULT_PLUGINS.items() if since > revision]
        self.assertIn("cios-accounts", new)
        self.assertIn("cios-agent-manager", new)
        self.assertEqual(upgraded["dsh"]["profile"]["bundles"], [*BUNDLES, *new])
        upgraded["dsh"]["profile"]["bundles"].remove("cios-accounts")
        manifest.write_text(json.dumps(upgraded))
        configure_plugins(profile, resources)
        self.assertEqual(json.loads(manifest.read_text()), upgraded)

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
            self.assertEqual(config["dsh"]["profile"]["bundles"], bundles + list(DEFAULT_PLUGINS))
            self.assertTrue(config["dsh"]["custom"])
            self.assertEqual(config["dependencies"]["custom-bundle"], "1.0.0")
            # A user disables a bundle after the first upgrade, then moves the app.
            config["dsh"]["profile"]["bundles"].remove("@copylee/dsh-remote-control")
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
