#!/bin/bash

. /lib/dracut-lib.sh
. /lib/dracut/modules.d/95rbdroot/rbd-root-lib.sh
. /etc/rbd-root.conf

target=$(getarg rd.rbd=)
root_device=$(getarg root=)
restore_xtrace=0
case $- in
    *x*) restore_xtrace=1; set +x ;;
esac
if [ -z "$target" ]; then
    if [ "$restore_xtrace" -eq 1 ]; then
        set -x
    fi
    unset target root_device restore_xtrace
    return 0
fi
rbd_root_parse "$target" || die "Invalid RBD target: $target"
if rbd_root_device_available "$root_device"; then
    info "Root device $root_device is already available; skipping RBD mapping"
    if [ "$restore_xtrace" -eq 1 ]; then
        set -x
    fi
    unset target root_device restore_xtrace
    return 0
fi
if [ -e /run/rbd-root-mapped ]; then
    if [ "$restore_xtrace" -eq 1 ]; then
        set -x
    fi
    unset target root_device restore_xtrace
    return 0
fi

[ -r "$VAULT_CLIENT_CERT" ] || die "Vault client certificate is missing from the host identity initrd"
[ -r "$VAULT_CLIENT_KEY" ] || die "Vault client key is missing from the host identity initrd"

discovery=$(/usr/libexec/bootc-netboot-discovery --rbd-only) ||
    die "Failed to discover Vault settings from DNS"
VAULT_ADDR=$(printf '%s' "$discovery" | jq --exit-status --raw-output '.vault_addr') ||
    die "DNS discovery did not return a Vault endpoint"
VAULT_AUTH_PATH=$(printf '%s' "$discovery" | jq --exit-status --raw-output '.vault_auth_path') ||
    die "DNS discovery did not return a Vault authentication path"
VAULT_AUTH_NAME=$(printf '%s' "$discovery" | jq --exit-status --raw-output '.vault_auth_name') ||
    die "DNS discovery did not return a Vault authentication name"
VAULT_SECRET_PATH=$(printf '%s' "$discovery" | jq --exit-status --raw-output '.vault_rbd_secret_path') ||
    die "DNS discovery did not return a CephX secret path"
VAULT_SECRET_FIELD=$(printf '%s' "$discovery" | jq --exit-status --raw-output '.vault_rbd_secret_field') ||
    die "DNS discovery did not return a CephX secret field"
unset discovery

install -d -m 0700 /run/bootc-vault
install -m 0600 "$VAULT_CLIENT_CERT" /run/bootc-vault/client.crt
install -m 0600 "$VAULT_CLIENT_KEY" /run/bootc-vault/client.key

install -d -m 0700 /run/ceph
keyfile=/run/ceph/rbd-root.key
headerfile=/run/ceph/vault-token-header
trap 'rm -f "$keyfile" "$headerfile" "$VAULT_CLIENT_CERT" "$VAULT_CLIENT_KEY"' EXIT

payload=$(jq --null-input --compact-output \
    --arg name "$VAULT_AUTH_NAME" \
    '{name: $name}') ||
    die "Failed to create the Vault certificate login request"

login=$(curl --silent --show-error --fail \
    --cacert "$VAULT_CA" \
    --cert "$VAULT_CLIENT_CERT" \
    --key "$VAULT_CLIENT_KEY" \
    --header 'Content-Type: application/json' \
    --data "$payload" \
    "$VAULT_ADDR/v1/$VAULT_AUTH_PATH") || die "Vault certificate authentication failed"
unset payload
token=$(printf '%s' "$login" | jq --exit-status --raw-output '.auth.client_token') ||
    die "Vault did not return an authentication token"
unset login

printf 'X-Vault-Token: %s\n' "$token" > "$headerfile"
chmod 0600 "$headerfile"
response=$(curl --silent --show-error --fail \
    --cacert "$VAULT_CA" \
    --cert "$VAULT_CLIENT_CERT" \
    --key "$VAULT_CLIENT_KEY" \
    --header "@$headerfile" \
    "$VAULT_ADDR/v1/$VAULT_SECRET_PATH") || die "Failed to retrieve the CephX key from Vault"
unset token
rm -f "$headerfile"

key=$(printf '%s' "$response" | jq --exit-status --raw-output ".data.data[\"$VAULT_SECRET_FIELD\"]") ||
    die "Vault response does not contain the configured CephX key field"
unset response

printf '%s' "$key" > "$keyfile"
unset key
chmod 0600 "$keyfile"
if [ "$restore_xtrace" -eq 1 ]; then
    set -x
fi
unset restore_xtrace

device=$(rbd map "$RBD_ROOT_TARGET" \
    --id "$CEPH_CLIENT_ID" \
    --keyfile "$keyfile" \
    --conf /etc/ceph/ceph.conf) ||
    die "Failed to map the RBD root image"
case "$device" in
    /dev/*) ;;
    *) die "RBD map did not return a device path" ;;
esac

wait_for_dev "$device" || die "Mapped RBD root device did not appear"
touch /run/rbd-root-mapped
