#!/bin/sh
# Stand-in for /usr/bin/security, for dev/pipe-accept.py only.
# Answers find-generic-password -s <service> -a <account> -w with the secret
# named in $FAKE_SECRETS ("account=secret,account=secret"); exit 44 otherwise,
# as macOS does for an item that is not there.
acct=""
while [ $# -gt 0 ]; do
  case "$1" in -a) acct="$2"; shift ;; esac
  shift
done
for pair in $(echo "$FAKE_SECRETS" | tr ',' ' '); do
  if [ "${pair%%=*}" = "$acct" ]; then echo "${pair#*=}"; exit 0; fi
done
echo "security: SecKeychainSearchCopyNext: The specified item could not be found in the keychain." >&2
exit 44
