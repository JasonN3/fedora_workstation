#!/bin/bash

. /lib/dracut-lib.sh
. /lib/dracut/modules.d/95rbdroot/rbd-root-lib.sh

target=$(getarg rd.rbd=)
[ -n "$target" ] || return 0
rbd_root_parse "$target" || die "Invalid RBD target: $target"
