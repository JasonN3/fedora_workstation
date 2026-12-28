#!/bin/bash

check() {
    return 0
}

depends() {
    echo network-manager rootfs-block
    return 0
}

installkernel() {
    instmods rbd
}

install() {
    inst_multiple rbd curl jq install chmod touch rm dig
    inst_simple "$moddir/rbd-root.conf" /etc/rbd-root.conf
    inst_simple /etc/ceph/ceph.conf
    inst_simple /etc/pki/tls/certs/ca-bundle.crt
    inst_simple /usr/libexec/bootc-netboot-discovery
    inst_simple "$moddir/rbd-root-lib.sh" /lib/dracut/modules.d/95rbdroot/rbd-root-lib.sh
    inst_hook cmdline 95 "$moddir/parse-rbd-root.sh"
    inst_hook initqueue/online 90 "$moddir/map-rbd-root.sh"
    dracut_need_initqueue
}
