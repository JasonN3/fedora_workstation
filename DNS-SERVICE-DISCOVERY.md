# DNS service discovery

The gaming image reads the first DHCP-provided DNS search suffix from
`/etc/resolv.conf`. No site-specific domain or remote endpoint/path is needed in
the image configuration. The initramfs needs DNS search configuration from
DHCP before it can contact Vault or Ceph.

Publish these SRV records in that suffix:

```dns
_vault._tcp.example.net.    300 IN SRV 10 0 8200 vault.example.net.
_rgw._tcp.example.net.      300 IN SRV 10 0 443  rgw.example.net.
_ceph-mon._tcp.example.net. 300 IN SRV 10 0 3300 mon1.example.net.
_ceph-mon._tcp.example.net. 300 IN SRV 10 0 3300 mon2.example.net.
_ceph-mon._tcp.example.net. 300 IN SRV 10 0 3300 mon3.example.net.
```

The SRV targets need matching A/AAAA records and TLS certificates valid for
Vault and RGW. Ceph uses its native `_ceph-mon._tcp` lookup. Vault and RGW use
HTTPS at the SRV target and port.
For Vault and RGW, the helper makes a stable selection by lowest priority,
highest weight, then target name; one SRV target per service avoids ambiguity.

Publish one TXT value per record under `_bootc-gaming.<suffix>`. The values are
site-specific and must not contain credentials. Required keys:

| TXT key | Purpose |
| --- | --- |
| `vault_auth_path` | Vault certificate-login API path |
| `vault_auth_name` | Vault certificate role/name |
| `vault_rbd_secret_path` | Vault path containing the CephX key |
| `vault_rbd_secret_field` | Field containing the CephX key |
| `vault_publisher_secret_path` | Vault path containing RGW credentials |
| `vault_access_key_field` | Field containing the RGW access key |
| `vault_secret_key_field` | Field containing the RGW secret key |
| `rgw_bucket` | S3 bucket used for boot artifacts |
| `rgw_public_path` | Public URL path to that bucket |
| `rgw_region` | S3 signing region |
| `rgw_prefix` | Optional object-key prefix; defaults to empty |

Each TXT string must be a single `key=value` pair. Vault paths are relative API
paths without a leading slash; RGW paths may include a leading slash. The CephX
key and RGW access keys remain in Vault. The certificate and key paths in the
image configuration are local paths.

The iPXE example script is unchanged; its example bootstrap URL is separate from
the runtime Vault/RGW discovery performed by the image.

## Disk installation and boot

The gaming image selects bootc's Composefs backend and uses the systemd-boot
loader on UEFI systems. Install it to a blank RBD-backed disk with
`bootc install to-disk --filesystem ext4 /dev/rbd/<pool>/<image>`. For VM
testing, attach that same RBD image as a virtual disk and boot from its ESP;
the initramfs sees the installed root UUID and skips the netboot RBD remap.
When booted through iPXE, the root UUID is absent until the initramfs maps the
image using `rd.rbd=`.

The installed system uses systemd-networkd for wired DHCP and
systemd-resolved for DNS. NetworkManager and Wi-Fi support are not installed.
`run0` is the privilege elevation command. A `/usr/local/bin/sudo` symlink
points to `run0` for command-name compatibility, while Fedora's protected
`/usr/bin/sudo` package remains installed.
