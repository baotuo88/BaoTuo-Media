#!/bin/sh
# Run from a trusted checkout on the Ubuntu host. Never source .env as shell code.
set -eu
umask 077
cd "$(dirname "$0")"
mode=source
compose_file=docker-compose.yml
if [ "${1:-}" = --images ]; then
    mode=images
    compose_file=docker-compose.images.yml
    shift
fi
dc() { docker compose --env-file .env -f "$compose_file" "$@"; }
maintenance() { dc --profile ops run --rm --no-deps -T maintenance "$@"; }
preflight() {
    test -f .env && test ! -L .env && test "$(stat -c %a .env)" = 600 || { echo 'Expected private deploy/.env (0600)' >&2; exit 1; }
    docker info >/dev/null
    dc --profile ops --profile drill config --format json | python3 preflight.py
}
case "${1:-}" in
    preflight) preflight ;;
    pull)
        test "$mode" = images || { echo 'pull requires --images' >&2; exit 2; }
        preflight
        dc --profile ops --profile drill pull db app web maintenance drill-db
        ;;
    start)
        preflight
        if [ "$mode" = images ]; then
            dc --profile ops --profile drill pull db app web maintenance drill-db
            dc up -d --no-build --pull never --wait
        else
            dc --profile ops build maintenance
            dc up -d --build --wait
        fi
        ;;
    status) dc ps; dc exec -T web wget -q -O /dev/null http://127.0.0.1:8080/; dc exec -T web wget -q -O - http://127.0.0.1:8080/api/v1/health; dc exec -T app alembic current ;;
    admin) dc exec app python -m app.cli create-admin ;;
    backup|inspect|list|verify|manifest|diagnose|retention) maintenance "$@" ;;
    restore) preflight; dc --profile drill up -d --wait drill-db; maintenance "$@" ;;
    *) echo 'Usage: sh deploy/ops.sh [--images] preflight|pull|start|status|admin|backup|inspect|list|verify|manifest|diagnose|retention|restore [args]' >&2; exit 2 ;;
esac
