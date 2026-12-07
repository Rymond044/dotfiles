#!/usr/bin/env bash
# Интерактивная установка; --plan не выполняет изменений.
set -euo pipefail
DOT="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")" && pwd)"
if ! command -v python3 >/dev/null; then
    echo 'Python 3.11+ is required. Install python3 using your distribution package manager, then rerun this command.' >&2
    exit 1
fi
python3 -c 'import sys; sys.exit(sys.version_info < (3, 11))' || {
    echo 'Python 3.11+ is required.' >&2; exit 1;
}
# gum необязателен: без него Python показывает обычный список с номерами.
exec python3 "$DOT/install/installer.py" "$@"
