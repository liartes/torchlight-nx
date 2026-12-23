#!/bin/bash
# PC -> Ryzen (~/renut-tl) : arbre torchlight (sans builds, ELF, dist, code généré) et SDK nfsmw-nx (sans sdk/out)
set -e
rsync -a --delete --exclude '/switch/out-*' --exclude '/switch/elf/' --exclude '/dist/' --exclude '/switch/generated/' \
  --exclude '/logs/' --exclude '/*-archive/' --exclude '/user-logs/' --exclude '/switch-logs/' --exclude '/census-archive/' --exclude '.git/' /srv/freebuff-lab/torchlight/ ryzen:renut-tl/torchlight/
rsync -a --delete --exclude '/sdk/out/' --exclude '.git/' /srv/freebuff-lab/nfsmw-nx/ ryzen:renut-tl/nfsmw-nx/
