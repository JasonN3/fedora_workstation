#!/bin/bash

rbd_root_device_path() {
    local root_arg=$1
    local device_dir=${2:-/dev/disk}
    local value

    case "$root_arg" in
        UUID=*)
            value=${root_arg#UUID=}
            [[ -n "$value" && "$value" != */* ]] || return 1
            printf '%s/by-uuid/%s\n' "$device_dir" "$value"
            ;;
        PARTUUID=*)
            value=${root_arg#PARTUUID=}
            [[ -n "$value" && "$value" != */* ]] || return 1
            printf '%s/by-partuuid/%s\n' "$device_dir" "$value"
            ;;
        LABEL=*)
            value=${root_arg#LABEL=}
            [[ -n "$value" && "$value" != */* ]] || return 1
            printf '%s/by-label/%s\n' "$device_dir" "$value"
            ;;
        PARTLABEL=*)
            value=${root_arg#PARTLABEL=}
            [[ -n "$value" && "$value" != */* ]] || return 1
            printf '%s/by-partlabel/%s\n' "$device_dir" "$value"
            ;;
        /dev/*)
            printf '%s\n' "$root_arg"
            ;;
        *)
            return 1
            ;;
    esac
}

rbd_root_device_available() {
    local root_device
    root_device=$(rbd_root_device_path "$1") || return 1
    [ -b "$root_device" ]
}

rbd_root_parse() {
    local spec

    spec=$1
    RBD_ROOT_TARGET=$spec

    case "$RBD_ROOT_TARGET" in
        */*) ;;
        *) return 1 ;;
    esac
    case "$RBD_ROOT_TARGET" in
        */*/*|/*|*/|*..*|*:* ) return 1 ;;
    esac

    RBD_ROOT_POOL=${RBD_ROOT_TARGET%%/*}
    RBD_ROOT_IMAGE=${RBD_ROOT_TARGET#*/}
    [ -n "$RBD_ROOT_POOL" ] && [ -n "$RBD_ROOT_IMAGE" ]
}
