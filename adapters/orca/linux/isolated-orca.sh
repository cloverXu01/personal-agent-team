#!/bin/sh
# Isolated server-only profile. Do not inherit a login shell, credentials or user CLI plugins.
set -eu
umask 077
base=${HOME:?}/.local/share/personal-team-orca
case "${1:-}" in
    serve) test -n "${INVOCATION_ID:-}" || exit 64
           set -- serve --bind 127.0.0.1 --port 17668 --refuse-public --no-pairing ;;
    version) set -- --version ;;
    status) set -- status --environment local --json ;;
    agents) set -- agent installed --environment local --json ;;
    bots) set -- bot list --environment local --json ;;
    workspaces) set -- worktree list --environment local --json ;;
    *) exit 64 ;;
esac
if [ "$1" = serve ]; then
    set -- --lock-file /profile/.server-lease -- /opt/orca/bin/orca-ide "$@"
else
    set -- -- /opt/orca/bin/orca-ide "$@"
fi
exec /usr/bin/bwrap --unshare-all --die-with-parent --new-session \
    --hostname orca-local --clearenv --setenv HOME /profile --setenv USER runner \
    --setenv SHELL /bin/sh --setenv PATH /opt/orca/bin:/usr/bin:/bin \
    --setenv LANG C.UTF-8 --setenv ORCA_USER_DATA_PATH /profile/data \
    --ro-bind /usr /usr --symlink usr/bin /bin --symlink usr/lib /lib \
    --symlink usr/lib64 /lib64 --proc /proc --dev /dev --tmpfs /tmp \
    --ro-bind "$base/passwd" /etc/passwd --ro-bind "$base/hosts" /etc/hosts \
    --ro-bind "$base/current" /opt/orca --bind "$base/profile" /profile \
    --chdir /profile "$@"
