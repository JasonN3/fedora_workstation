#!/bin/bash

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
