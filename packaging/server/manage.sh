#!/bin/sh
# Author: Vagan Sarukhanov
# Company: Magnetoring LLC (Armenia)
# Email: vagan@magnetoring.am
# Date: 21.12.2026
set -eu
umask 077
cd "$(dirname "$0")"
exec python3 -I -B ./manage.py "$@"
