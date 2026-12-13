"""Run one command inside a private root. Started by the runner as

    unshare -rmnpf -- python -I jail.py <workspace> -- <command...>

so this process is PID 1 of fresh user, mount, PID and network namespaces. It builds a root filesystem on
tmpfs, pivots into it and detaches the host root, then execs the command. Inside, the only things visible
are: the workspace (read-write, at /workspace), the Python installation and system libraries (read-only),
a fresh /tmp, a private /proc showing only this run's processes, and /dev/null, /dev/zero, /dev/urandom.
Host files, other workspaces, the runner's code and its environment are not reachable (D33).

Any failure here exits non-zero before the command runs: isolation is never silently weakened.
"""
import ctypes
import os
import sys

MS_RDONLY, MS_NOSUID, MS_NODEV, MS_NOEXEC = 1, 2, 4, 8
MS_REMOUNT, MS_BIND, MS_REC, MS_PRIVATE = 32, 4096, 16384, 1 << 18
MNT_DETACH = 2
PR_SET_NO_NEW_PRIVS = 38
PIVOT_ROOT_NR = {"x86_64": 155, "aarch64": 41}
ST_FLAGS = {1: MS_RDONLY, 2: MS_NOSUID, 4: MS_NODEV, 8: MS_NOEXEC}  # statvfs f_flag -> mount flag

_libc = ctypes.CDLL(None, use_errno=True)


def _check(rc: int, what: str) -> None:
    if rc != 0:
        err = ctypes.get_errno()
        raise OSError(err, f"{what}: {os.strerror(err)}")


def _mount(src: str | None, target: str, fstype: str | None, flags: int, data: str | None = None) -> None:
    enc = lambda s: s.encode() if s is not None else None  # noqa: E731
    _check(_libc.mount(enc(src), enc(target), enc(fstype), flags, enc(data)), f"mount {src} on {target}")


def _bind(src: str, root: str, *, writable: bool = False) -> None:
    dst = root + src if not src.startswith(root) else src
    if os.path.isdir(src):
        os.makedirs(dst, exist_ok=True)
    else:
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        with open(dst, "a"):
            pass
    _mount(src, dst, None, MS_BIND | MS_REC)
    # A bind mount inherits locked flags (nosuid, nodev...) from its source; a remount must keep them.
    locked = 0
    f_flag = os.statvfs(src).f_flag
    for st, ms in ST_FLAGS.items():
        if f_flag & st:
            locked |= ms
    flags = MS_BIND | MS_REMOUNT | MS_NOSUID | locked | (0 if writable else MS_RDONLY)
    if writable:
        flags &= ~MS_RDONLY
    _mount(None, dst, None, flags)


def _system_paths() -> list[str]:
    paths = ["/usr", "/lib", "/lib64", "/lib32", "/bin", "/sbin"]
    for p in {sys.prefix, sys.base_prefix, os.path.dirname(os.path.realpath(sys.executable))}:
        if not any(p == q or p.startswith(q + "/") for q in ("/usr",)):
            paths.append(p)
    return paths


def build_root(workspace: str) -> str:
    _mount(None, "/", None, MS_REC | MS_PRIVATE)
    root = os.path.join(workspace, ".jailroot")
    os.makedirs(root, exist_ok=True)
    _mount("tmpfs", root, "tmpfs", MS_NOSUID | MS_NODEV, "size=16m,mode=0755")
    for p in _system_paths():
        if os.path.islink(p):
            os.symlink(os.readlink(p), root + p)
        elif os.path.exists(p):
            _bind(p, root)
    os.makedirs(root + "/workspace")
    _mount(workspace, root + "/workspace", None, MS_BIND)  # not recursive: .jailroot stays an empty dir inside
    _mount(None, root + "/workspace", None, MS_BIND | MS_REMOUNT | MS_NOSUID | MS_NODEV)
    os.makedirs(root + "/tmp")
    _mount("tmpfs", root + "/tmp", "tmpfs", MS_NOSUID | MS_NODEV, "size=64m,mode=1777")
    os.makedirs(root + "/proc")
    _mount("proc", root + "/proc", "proc", MS_NOSUID | MS_NODEV | MS_NOEXEC)
    os.makedirs(root + "/dev")
    for dev in ("null", "zero", "urandom"):
        _bind(f"/dev/{dev}", root, writable=True)
    os.makedirs(root + "/etc")
    with open(root + "/etc/passwd", "w") as f:
        f.write("sandbox:x:0:0:sandbox:/workspace:/bin/sh\n")
    with open(root + "/etc/group", "w") as f:
        f.write("sandbox:x:0:\n")
    _mount(None, root, None, MS_BIND | MS_REMOUNT | MS_RDONLY | MS_NOSUID | MS_NODEV)
    return root


def enter(root: str) -> None:
    old = root + "/workspace/.jailroot"  # an empty directory on the new root's tree, used as pivot target
    os.makedirs(old, exist_ok=True)
    nr = PIVOT_ROOT_NR.get(os.uname().machine)
    if nr is None:
        raise OSError(0, f"pivot_root syscall number unknown for {os.uname().machine}")
    _check(_libc.syscall(nr, root.encode(), old.encode()), "pivot_root")
    os.chdir("/")
    _check(_libc.umount2(b"/workspace/.jailroot", MNT_DETACH), "detach host root")
    _check(_libc.prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0), "no_new_privs")
    os.chdir("/workspace")


def main(argv: list[str]) -> int:
    if len(argv) < 4 or argv[2] != "--":
        print("usage: jail.py <workspace> -- <command...>", file=sys.stderr)
        return 2
    workspace, cmd = os.path.realpath(argv[1]), argv[3:]
    if os.getpid() != 1:
        print("jail: not PID 1 of a new PID namespace; refusing to run", file=sys.stderr)
        return 3
    try:
        enter(build_root(workspace))
    except OSError as exc:
        print(f"jail: isolation setup failed, not running the command: {exc}", file=sys.stderr)
        return 4
    os.execve(cmd[0], cmd, os.environ)
    return 5  # unreachable


if __name__ == "__main__":
    sys.exit(main(sys.argv))
