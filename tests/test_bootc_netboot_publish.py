import importlib.util
from importlib.machinery import SourceFileLoader
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


SCRIPT = (
    Path(__file__).resolve().parents[1]
    / "rootfs.gaming/usr/libexec/bootc-netboot-publish"
)
LOADER = SourceFileLoader("bootc_netboot_publish", str(SCRIPT))
SPEC = importlib.util.spec_from_loader("bootc_netboot_publish", LOADER)
PUBLISHER = importlib.util.module_from_spec(SPEC)
LOADER.exec_module(PUBLISHER)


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

    def test_parse_bls_entry_appends_repeated_options(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            bls = Path(temp_dir) / "entry.conf"
            bls.write_text(
                "options root=UUID=abc\noptions ip=dhcp rd.neednet=1\n",
                encoding="utf-8",
            )
            entry = PUBLISHER.parse_bls_entry(bls)
            self.assertEqual(
                entry["options"],
                "root=UUID=abc ip=dhcp rd.neednet=1",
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
        entry = {
            "linux": "/vmlinuz",
            "efi": None,
            "initrd": ["/initramfs.img"],
            "options": "root=UUID=old",
        }
        entry_digest = PUBLISHER.bls_entry_digest(entry)
        changed_entry_digest = PUBLISHER.bls_entry_digest(
            dict(entry, options="root=UUID=new")
        )

        with tempfile.TemporaryDirectory() as temp_dir:
            state_path = Path(temp_dir) / "published.json"
            self.assertFalse(
                PUBLISHER.publication_matches(
                    config, published, entry_digest, state_path
                )
            )
            PUBLISHER.record_publication(
                config, published, entry_digest, state_path
            )
            self.assertTrue(
                PUBLISHER.publication_matches(
                    config, published, entry_digest, state_path
                )
            )
            self.assertFalse(
                PUBLISHER.publication_matches(
                    config, published, changed_entry_digest, state_path
                )
            )
            self.assertFalse(
                PUBLISHER.publication_matches(
                    config, selected, entry_digest, state_path
                )
            )

    def test_initial_publication_invalidates_old_marker_before_attempt(self):
        config = {
            "rgw_endpoint": "https://rgw",
            "rgw_bucket": "gaming",
            "rgw_prefix": "",
            "rgw_public_base": "https://rgw/gaming",
            "rgw_region": "us-east-1",
            "vault_client_cert": "/unused/client.crt",
            "vault_client_key": "/unused/client.key",
        }
        prior = {"stateroot": "fedora", "checksum": "a" * 64, "serial": "0"}

        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            state_path = root / "published.json"
            PUBLISHER.record_publication(config, prior, "previous-entry", state_path)
            client_cert = root / "client.crt"
            client_key = root / "client.key"
            client_cert.touch()
            client_key.touch()
            invalidate = PUBLISHER.invalidate_publication

            with (
                patch.object(PUBLISHER, "read_config", return_value=config),
                patch.object(
                    PUBLISHER,
                    "invalidate_publication",
                    side_effect=lambda: invalidate(state_path),
                ),
                patch.object(PUBLISHER, "load_initial_entry", return_value=(None, {})),
                patch.object(
                    PUBLISHER,
                    "publish_entry",
                    side_effect=RuntimeError("publication failed"),
                ),
                patch(
                    "sys.argv",
                    [
                        "bootc-netboot-publish",
                        "--initial",
                        "--client-cert",
                        str(client_cert),
                        "--client-key",
                        str(client_key),
                    ],
                ),
            ):
                with self.assertRaisesRegex(RuntimeError, "publication failed"):
                    PUBLISHER.main()

            self.assertFalse(state_path.exists())


if __name__ == "__main__":
    unittest.main()
