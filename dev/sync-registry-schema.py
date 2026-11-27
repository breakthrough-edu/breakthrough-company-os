#!/usr/bin/env python3
"""sync-registry-schema.py: print the registry contract into this repo.

registry-schema.json is the whole contract between my-second-brain and
breakthrough-company-os (decision 2026-11-11 two repos, item 4). Its source
lives in my-second-brain; this repo carries a copy because a company computer
has no brain installed. The copy is never edited by hand: this script prints
it from a my-second-brain checkout, and dev/pipe-accept.py --msb <checkout>
fails when the two differ.

    python3 dev/sync-registry-schema.py --msb <my-second-brain checkout>          # print
    python3 dev/sync-registry-schema.py --msb <my-second-brain checkout> --check  # exit 1 on drift
"""
import argparse
import os
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
COPY = os.path.join(HERE, "..", "breakthrough-company-os", "scripts", "pipe", "registry-schema.json")


def source(msb):
    return os.path.join(msb, "my-second-brain", "scripts", "registry", "registry-schema.json")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--msb", required=True, help="a my-second-brain checkout (repo root)")
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()
    src = source(a.msb)
    if not os.path.exists(src):
        print("FAILED: %s is not there" % src)
        return 2
    same = os.path.exists(COPY) and open(src, "rb").read() == open(COPY, "rb").read()
    if a.check:
        print("SAME: the copy matches %s" % src if same else "DRIFT: the copy differs from %s" % src)
        return 0 if same else 1
    shutil.copyfile(src, COPY)
    print("PRINTED: %s from %s" % (os.path.normpath(COPY), src))
    return 0


if __name__ == "__main__":
    sys.exit(main())
