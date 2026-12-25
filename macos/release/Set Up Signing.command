#!/bin/bash
# Start in the user's own terminal. Never receive a password in this script.
set -eu
cd "$(dirname "$0")"
result=0
/usr/bin/python3 -I signing.py setup || result=$?
# Terminal may otherwise close the window as soon as setup finishes.
if test -t 0; then
    read -r -p 'Press Return to close setup.' || true
fi
exit "$result"
