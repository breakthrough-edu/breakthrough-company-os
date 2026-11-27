#!/bin/sh
# Stand-in for /usr/bin/security, for dev/watcher-accept.py only.
# find-generic-password -s <service> -a <account> [-w]: with -w it prints the secret named in
# $FAKE_SECRETS ("account=secret,account=secret"); without -w it prints only that the item exists
# (as macOS prints attributes, never the password). Exit 44 when there is no such item. Every call
# is counted in $FAKE_SECURITY_LOG (with or without -w; never the secret).
acct=""
want=""
while [ $# -gt 0 ]; do
  case "$1" in -a) acct="$2"; shift ;; -w) want="1" ;; esac
  shift
done
[ -n "$FAKE_SECURITY_LOG" ] && echo "find account=$acct w=${want:-0}" >> "$FAKE_SECURITY_LOG"
for pair in $(echo "$FAKE_SECRETS" | tr ',' ' '); do
  if [ "${pair%%=*}" = "$acct" ]; then
    if [ -n "$want" ]; then echo "${pair#*=}"; else echo "keychain: \"login\" class: \"genp\" account: \"$acct\""; fi
    exit 0
  fi
done
echo "security: SecKeychainSearchCopyNext: The specified item could not be found in the keychain." >&2
exit 44
