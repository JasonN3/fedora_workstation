import importlib.util
from importlib.machinery import SourceFileLoader
import hashlib
import json
import os
import shlex
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


SCRIPT = (
    Path(__file__).resolve().parents[1]
    / "rootfs.gaming/usr/libexec/bootc-netboot-publish"
)
DISCOVERY_SCRIPT = (
    Path(__file__).resolve().parents[1]
    / "rootfs.gaming/usr/libexec/bootc-netboot-discovery"
)
RBD_ROOT_LIB = (
    Path(__file__).resolve().parents[1]
    / "rootfs.gaming/usr/lib/dracut/modules.d/95rbdroot/rbd-root-lib.sh"
)
LOADER = SourceFileLoader("bootc_netboot_publish", str(SCRIPT))
SPEC = importlib.util.spec_from_loader("bootc_netboot_publish", LOADER)
PUBLISHER = importlib.util.module_from_spec(SPEC)
LOADER.exec_module(PUBLISHER)


class RbdRootTests(unittest.TestCase):
    def test_root_argument_resolves_to_device_path(self):
        cases = {
            "UUID=abc-123": "by-uuid/abc-123",
            "PARTUUID=def-456": "by-partuuid/def-456",
            "LABEL=game root": "by-label/game root",
            "PARTLABEL=system": "by-partlabel/system",
            "/dev/rbd0": "/dev/rbd0",
        }
        with tempfile.TemporaryDirectory() as temp_dir:
            for root_arg, expected in cases.items():
                with self.subTest(root_arg=root_arg):
                    result = subprocess.run(
                        [
                            "bash",
                            "-c",
                            'source "$1"; rbd_root_device_path "$2" "$3"',
                            "test-rbd-root",
                            str(RBD_ROOT_LIB),
                            root_arg,
                            temp_dir,
                        ],
                        check=False,
                        capture_output=True,
                        text=True,
                    )
                    self.assertEqual(result.returncode, 0, result.stderr)
                    if expected.startswith("/"):
                        self.assertEqual(result.stdout.strip(), expected)
                    else:
                        self.assertEqual(
                            result.stdout.strip(),
                            f"{temp_dir}/{expected}",
                        )

    def test_root_argument_rejects_malformed_identifiers(self):
        result = subprocess.run(
            [
                "bash",
                "-c",
                'source "$1"; rbd_root_device_path "$2" "$3"',
                "test-rbd-root",
                str(RBD_ROOT_LIB),
                "UUID=../rbd0",
                "/dev/disk",
            ],
            check=False,
            capture_output=True,
            text=True,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout, "")


class DiscoveryTests(unittest.TestCase):
    def run_discovery(self, resolv_conf, answers, *arguments):
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        root = Path(temp_dir.name)
        bin_dir = root / "bin"
        bin_dir.mkdir()
        resolver = root / "resolv.conf"
        resolver.write_text(resolv_conf, encoding="utf-8")
        fake_dig = bin_dir / "dig"
        lines = [
            "#!/bin/bash",
            'args=("$@")',
            'record_type=${args[-2]}',
            'owner=${args[-1]}',
            'case "$record_type:$owner" in',
        ]
        for (record_type, owner), answer in answers.items():
            lines.extend(
                (
                    f"    {shlex.quote(f'{record_type}:{owner}')})",
                    "        cat <<'ANSWER'",
                    answer.rstrip("\n"),
                    "ANSWER",
                    "        ;;",
                )
            )
        lines.extend(("    *) exit 1 ;;", "esac", ""))
        fake_dig.write_text("\n".join(lines), encoding="utf-8")
        fake_dig.chmod(0o755)
        environment = os.environ.copy()
        environment["PATH"] = f"{bin_dir}{os.pathsep}{environment['PATH']}"
        environment["BOOTC_NETBOOT_RESOLV_CONF"] = str(resolver)
        return subprocess.run(
            [str(DISCOVERY_SCRIPT), *arguments],
            check=False,
            capture_output=True,
            text=True,
            env=environment,
        )

    def test_discovery_uses_dhcp_search_domain_for_srv_and_txt(self):
        answers = {
            ("SRV", "_vault._tcp.host.example.net"): (
                "10 0 8200 vault-z.example.net.\n"
                "10 5 8201 vault-a.example.net.\n"
                "20 0 8202 vault-backup.example.net.\n"
            ),
            ("SRV", "_rgw._tcp.host.example.net"): "10 0 443 rgw.example.net.\n",
            ("TXT", "_bootc-gaming.host.example.net"): "".join(
                f'"{item}"\n'
                for item in (
                    "vault_auth_path=auth/test/login",
                    "vault_auth_name=certificate",
                    "vault_rbd_secret_path=kv/data/test/rbd",
                    "vault_rbd_secret_field=ceph_key",
                    "vault_publisher_secret_path=kv/data/test/publisher",
                    "vault_access_key_field=access",
                    "vault_secret_key_field=secret",
                    "rgw_bucket=test-bucket",
                    "rgw_prefix=/boot/cache/",
                    "rgw_public_path=/test-bucket",
                    "rgw_region=us-east-1",
                )
            ),
        }
        result = self.run_discovery("search host.example.net other.example.net\n", answers)
        self.assertEqual(result.returncode, 0, result.stderr)
        settings = json.loads(result.stdout)
        self.assertEqual(settings["vault_addr"], "https://vault-a.example.net:8201")
        self.assertEqual(settings["rgw_endpoint"], "https://rgw.example.net:443")
        self.assertEqual(
            settings["rgw_public_base"],
            "https://rgw.example.net:443/test-bucket",
        )
        self.assertEqual(settings["rgw_prefix"], "boot/cache")

    def test_rbd_discovery_does_not_require_rgws_or_publisher_settings(self):
        answers = {
            ("SRV", "_vault._tcp.boot.example.net"): "10 0 8200 vault.example.net.\n",
            ("TXT", "_bootc-gaming.boot.example.net"): "".join(
                f'"{item}"\n'
                for item in (
                    "vault_auth_path=auth/test/login",
                    "vault_auth_name=certificate",
                    "vault_rbd_secret_path=kv/data/test/rbd",
                    "vault_rbd_secret_field=ceph_key",
                )
            ),
        }
        result = self.run_discovery(
            "search boot.example.net\n", answers, "--rbd-only"
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        settings = json.loads(result.stdout)
        self.assertEqual(settings["vault_addr"], "https://vault.example.net:8200")
        self.assertNotIn("rgw_endpoint", settings)

    def test_srv_selection_is_case_insensitive_and_order_independent(self):
        txt_answer = "".join(
            f'"{item}"\n'
            for item in (
                "vault_auth_path=auth/test/login",
                "vault_auth_name=certificate",
                "vault_rbd_secret_path=kv/data/test/rbd",
                "vault_rbd_secret_field=ceph_key",
            )
        )
        records = (
            "10 1 8200 Z-vault.example.net.\n"
            "10 1 8200 a-vault.example.net.\n"
        )
        results = []
        for answer in (records, "".join(reversed(records.splitlines(keepends=True)))):
            result = self.run_discovery(
                "search boot.example.net\n",
                {
                    ("SRV", "_vault._tcp.boot.example.net"): answer,
                    ("TXT", "_bootc-gaming.boot.example.net"): txt_answer,
                },
                "--rbd-only",
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            results.append(json.loads(result.stdout)["vault_addr"])

        self.assertEqual(results, ["https://a-vault.example.net:8200"] * 2)

    def test_failed_service_discovery_does_not_emit_success_json(self):
        rbd_txt = "".join(
            f'"{item}"\n'
            for item in (
                "vault_auth_path=auth/test/login",
                "vault_auth_name=certificate",
                "vault_rbd_secret_path=kv/data/test/rbd",
                "vault_rbd_secret_field=ceph_key",
            )
        )
        failed_vault = self.run_discovery(
            "search boot.example.net\n",
            {("TXT", "_bootc-gaming.boot.example.net"): rbd_txt},
            "--rbd-only",
        )
        self.assertNotEqual(failed_vault.returncode, 0)
        self.assertEqual(failed_vault.stdout, "")

        publisher_txt = rbd_txt + "".join(
            f'"{item}"\n'
            for item in (
                "vault_publisher_secret_path=kv/data/test/publisher",
                "vault_access_key_field=access",
                "vault_secret_key_field=secret",
                "rgw_bucket=test-bucket",
                "rgw_public_path=/test-bucket",
                "rgw_region=us-east-1",
            )
        )
        failed_rgw = self.run_discovery(
            "search boot.example.net\n",
            {
                ("TXT", "_bootc-gaming.boot.example.net"): publisher_txt,
                ("SRV", "_vault._tcp.boot.example.net"): "10 0 8200 vault.example.net.\n",
            },
        )
        self.assertNotEqual(failed_rgw.returncode, 0)
        self.assertEqual(failed_rgw.stdout, "")

    def test_discovery_requires_dhcp_search_domain(self):
        result = self.run_discovery("nameserver 192.0.2.1\n", {})
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("search domain", result.stderr)

    def test_discovery_rejects_url_components_in_vault_paths(self):
        answer = "".join(
            f'"{item}"\n'
            for item in (
                "vault_auth_path=auth/test?redirect=elsewhere",
                "vault_auth_name=certificate",
                "vault_rbd_secret_path=kv/data/test/rbd",
                "vault_rbd_secret_field=ceph_key",
            )
        )
        result = self.run_discovery(
            "search boot.example.net\n",
            {("TXT", "_bootc-gaming.boot.example.net"): answer},
            "--rbd-only",
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("invalid vault_auth_path", result.stderr)

    def test_discovery_rejects_invalid_rgw_prefix_segments(self):
        for prefix in ("boot//cache", "boot/../cache"):
            with self.subTest(prefix=prefix):
                answer = "".join(
                    f'"{item}"\n'
                    for item in (
                        "vault_auth_path=auth/test/login",
                        "vault_auth_name=certificate",
                        "vault_rbd_secret_path=kv/data/test/rbd",
                        "vault_rbd_secret_field=ceph_key",
                        "vault_publisher_secret_path=kv/data/test/publisher",
                        "vault_access_key_field=access",
                        "vault_secret_key_field=secret",
                        "rgw_bucket=test-bucket",
                        f"rgw_prefix={prefix}",
                        "rgw_public_path=/test-bucket",
                        "rgw_region=us-east-1",
                    )
                )
                result = self.run_discovery(
                    "search boot.example.net\n",
                    {
                        ("TXT", "_bootc-gaming.boot.example.net"): answer,
                        ("SRV", "_vault._tcp.boot.example.net"): (
                            "10 0 8200 vault.example.net.\n"
                        ),
                    },
                )
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("invalid rgw_prefix", result.stderr)


class PublisherTests(unittest.TestCase):
    def test_composefs_bls_entry_matches_selected_deployment(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            boot_dir = Path(temp_dir)
            (boot_dir / "vmlinuz").write_bytes(b"kernel")
            (boot_dir / "initramfs.img").write_bytes(b"initramfs")
            boot_digest = hashlib.sha256(b"kernelinitramfs").hexdigest()
            bls_dir = boot_dir / "loader/entries"
            bls_dir.mkdir(parents=True)
            entry_path = bls_dir / "selected.conf"
            entry_path.write_text(
                "linux /vmlinuz\n"
                "initrd /initramfs.img\n"
                "options root=UUID=abc composefs.digest=v1-sha512-12:"
                f"{'a' * 128} ro\n",
                encoding="utf-8",
            )
            deployment = {
                "boot_digest": boot_digest,
                "verity": "a" * 128,
            }

            selected_path, entry = PUBLISHER.load_selected_entry(
                bls_dir, deployment, boot_dir
            )

            self.assertEqual(selected_path, entry_path)
            self.assertTrue(PUBLISHER.matches_deployment(entry, deployment, boot_dir))

    def test_composefs_bls_selection_disambiguates_shared_boot_artifacts(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            boot_dir = Path(temp_dir)
            (boot_dir / "vmlinuz").write_bytes(b"kernel")
            (boot_dir / "initramfs.img").write_bytes(b"initramfs")
            boot_digest = hashlib.sha256(b"kernelinitramfs").hexdigest()
            bls_dir = boot_dir / "loader/entries"
            bls_dir.mkdir(parents=True)
            for name, verity in (("current", "a" * 128), ("staged", "b" * 128)):
                (bls_dir / f"{name}.conf").write_text(
                    "linux /vmlinuz\n"
                    "initrd /initramfs.img\n"
                    f"options root=UUID=abc composefs={verity} ro\n",
                    encoding="utf-8",
                )

            selected_path, _ = PUBLISHER.load_selected_entry(
                bls_dir,
                {"boot_digest": boot_digest, "verity": "b" * 128},
                boot_dir,
            )

        self.assertEqual(selected_path.name, "staged.conf")

    def test_choose_boot_entry_prefers_stage_unless_rollback_is_queued(self):
        status = {
            "status": {
                "booted": {
                    "composefs": {
                        "bootType": "Bls",
                        "bootDigest": "a" * 64,
                        "verity": "1" * 128,
                    }
                },
                "staged": {
                    "composefs": {
                        "bootType": "Bls",
                        "bootDigest": "b" * 64,
                        "verity": "2" * 128,
                    },
                    "downloadOnly": False,
                },
                "rollback": {
                    "composefs": {
                        "bootType": "Bls",
                        "bootDigest": "c" * 64,
                        "verity": "3" * 128,
                    }
                },
                "rollbackQueued": False,
            }
        }

        self.assertEqual(
            PUBLISHER.choose_boot_entry(status),
            {"boot_digest": "b" * 64, "verity": "2" * 128},
        )
        status["status"]["rollbackQueued"] = True
        self.assertEqual(
            PUBLISHER.choose_boot_entry(status),
            {"boot_digest": "c" * 64, "verity": "3" * 128},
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
            "rgw_endpoint": "https://rgw.invalid",
            "rgw_bucket": "test-bucket",
            "rgw_prefix": "",
            "rgw_public_base": "https://rgw.invalid/test-bucket",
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
            "rgw_endpoint": "https://rgw.invalid",
            "rgw_bucket": "test-bucket",
            "rgw_prefix": "",
            "rgw_public_base": "https://rgw.invalid/test-bucket",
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
                    "discover_settings",
                    return_value={
                        "vault_publisher_secret_path": "kv/data/test/publisher"
                    },
                ),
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
