#!/bin/sh
# Integration test for local.aix_chroot.chroot_exec against a real chroot (Linux, as root).
# Builds a minimal chroot that contains only Python and /bin/sh, then runs test.yml
# through the local connection, or through the inventory and options given as arguments.
# Usage: sudo tests/integration/local_chroot/run.sh [ansible-playbook options]
#   e.g. run.sh -i 'testhost,' -e ansible_host=127.0.0.1 -e ansible_user=admin -b
set -eu
[ "$(id -u)" = 0 ] || { echo "run as root (chroot needs it)"; exit 1; }
here=$(cd "$(dirname "$0")" && pwd)
coll=$(cd "$here/../../.." && pwd)
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
root="$work/alt_inst"

copy_with_libs() {
    for f in "$@" $(ldd "$@" 2>/dev/null | grep -o '/[^ ]*' | grep -v ':$'); do
        [ -e "$f" ] || continue
        mkdir -p "$root$(dirname "$f")"
        cp -L "$f" "$root$f"
    done
}

py=$(readlink -f "$(command -v python3)")
copy_with_libs "$py" /bin/sh /bin/cat /bin/echo
stdlib=$(python3 -c 'import sysconfig; print(sysconfig.get_paths()["stdlib"])')
mkdir -p "$root$stdlib"
( cd "$stdlib" && tar cf - --exclude=site-packages --exclude=dist-packages --exclude=__pycache__ \
    --exclude=test --exclude=idlelib --exclude=tkinter . ) | ( cd "$root$stdlib" && tar xf - )
mkdir -p "$root/opt/freeware/bin" "$root/tmp" "$root/etc"
chmod 1777 "$root/tmp"
ln -s "$py" "$root/opt/freeware/bin/python3"
echo "alternate rootvg" > "$root/etc/marker"
# A second interpreter, like AIX's /opt/freeware/libexec/python3.9_32 for dnf, that records its use.
mkdir -p "$root/opt/freeware/libexec"
printf '#!/bin/sh\necho used > /tmp/python3.9_32_used\nexec %s "$@"\n' "$py" > "$root/opt/freeware/libexec/python3.9_32"
chmod 755 "$root/opt/freeware/libexec/python3.9_32"
# The play's ansible_python_interpreter is the controller's Python; make it exist inside the chroot too.
pbpy=$(ansible-playbook --version | sed -n 's/^ *python version = .*(\(\/[^)]*\))$/\1/p')
[ -z "$pbpy" ] || [ -e "$root$pbpy" ] || { mkdir -p "$root$(dirname "$pbpy")"; ln -s "$py" "$root$pbpy"; }

mkdir -p "$work/collections/ansible_collections/local"
ln -s "$coll" "$work/collections/ansible_collections/local/aix_chroot"

chmod 755 "$work"
[ $# -gt 0 ] || set -- -i localhost, -c local
ANSIBLE_COLLECTIONS_PATH="$work/collections" ANSIBLE_PIPELINING=False ANSIBLE_HOST_KEY_CHECKING=False \
    ansible-playbook "$@" "$here/test.yml" -e "alt_root=$root"
echo "integration test passed"
