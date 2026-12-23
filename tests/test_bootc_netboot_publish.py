import tempfile
import types
import unittest
from pathlib import Path


SCRIPT = (
    Path(__file__).resolve().parents[1]
    / "rootfs.gaming/usr/libexec/bootc-netboot-publish"
)
PUBLISHER = types.ModuleType("bootc_netboot_publish")
exec(
    compile(SCRIPT.read_text(encoding="utf-8"), str(SCRIPT), "exec"),
    PUBLISHER.__dict__,
)


class PublisherTests(unittest.TestCase):
    def test_bls_bootlink_resolves_to_deployment_identity(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            sysroot = Path(temp_dir)
            deploy_root = sysroot / "ostree/deploy/fedora/deploy"
            deploy_root.mkdir(parents=True)
            deployment_dir = deploy_root / ("b" * 64 + ".7")
            deployment_dir.mkdir()

            bootlink_dir = sysroot / "ostree/boot.1/fedora" / ("a" * 64)
            bootlink_dir.mkdir(parents=True)
            bootlink = bootlink_dir / "2"
            bootlink.symlink_to(
                Path("../../../deploy/fedora/deploy") / deployment_dir.name
            )
            entry = {
                "options": (
                    "root=UUID=abc ostree=/ostree/boot.1/fedora/"
                    f"{'a' * 64}/2 ro"
                )
            }

            self.assertTrue(
                PUBLISHER.matches_deployment(
                    entry,
                    {"stateroot": "fedora", "checksum": "b" * 64, "serial": "7"},
                    sysroot,
                )
            )
            self.assertFalse(
                PUBLISHER.matches_deployment(
                    entry,
                    {"stateroot": "fedora", "checksum": "a" * 64, "serial": "2"},
                    sysroot,
                )
            )

    def test_publication_marker_skips_only_last_successful_selection(self):
        config = {
            "rgw_endpoint": "https://rgw",
            "rgw_bucket": "gaming",
            "rgw_prefix": "",
            "rgw_public_base": "https://rgw/gaming",
            "rgw_region": "us-east-1",
        }
        published = {"stateroot": "fedora", "checksum": "a" * 64, "serial": "0"}
        selected = {"stateroot": "fedora", "checksum": "b" * 64, "serial": "1"}

        with tempfile.TemporaryDirectory() as temp_dir:
            state_path = Path(temp_dir) / "published.json"
            self.assertFalse(
                PUBLISHER.publication_matches(config, published, state_path)
            )
            PUBLISHER.record_publication(config, published, state_path)
            self.assertTrue(
                PUBLISHER.publication_matches(config, published, state_path)
            )
            self.assertFalse(
                PUBLISHER.publication_matches(config, selected, state_path)
            )


if __name__ == "__main__":
    unittest.main()
