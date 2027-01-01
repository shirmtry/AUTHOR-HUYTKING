"""GitHub setup using environment or an existing GitHub Windows credential.

Tokens stay in memory and child process environments; never saved to a file.
"""
from __future__ import annotations

import argparse
import base64
import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path
import subprocess
import sys
import urllib.error
import urllib.request

ROOT = Path(r"D:\AUTHOR-HUYTKING")
GIT = ROOT / "tools/git/cmd/git.exe"
GH = ROOT / "tools/gh/gh.exe"


class Credential(ctypes.Structure):
    _fields_ = [("Flags", wintypes.DWORD), ("Type", wintypes.DWORD),
                ("TargetName", wintypes.LPWSTR), ("Comment", wintypes.LPWSTR),
                ("LastWritten", wintypes.FILETIME), ("CredentialBlobSize", wintypes.DWORD),
                ("CredentialBlob", ctypes.POINTER(ctypes.c_ubyte)),
                ("Persist", wintypes.DWORD), ("AttributeCount", wintypes.DWORD),
                ("Attributes", ctypes.c_void_p), ("TargetAlias", wintypes.LPWSTR),
                ("UserName", wintypes.LPWSTR)]


def github_token():
    for name in ("GH_TOKEN", "GITHUB_TOKEN"):
        if os.environ.get(name):
            return os.environ[name], "process_environment"
    api = ctypes.WinDLL("advapi32", use_last_error=True)
    pointer = ctypes.POINTER(Credential)()
    api.CredReadW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(ctypes.POINTER(Credential))]
    api.CredFree.argtypes = [ctypes.c_void_p]
    # Only the exact GitHub Git credential is requested. No credential enumeration.
    if not api.CredReadW("git:https://github.com", 1, 0, ctypes.byref(pointer)):
        return None, "no_D_drive_login_or_GitHub_credential"
    try:
        raw = ctypes.string_at(pointer.contents.CredentialBlob, pointer.contents.CredentialBlobSize)
        for encoding in ("utf-16-le", "utf-8"):
            try:
                token = raw.decode(encoding).rstrip("\x00")
            except UnicodeError:
                continue
            if token.startswith(("ghp_", "gho_", "ghu_", "ghs_", "github_pat_")) or (len(token) == 40 and all(c in "0123456789abcdefABCDEF" for c in token)):
                return token, "existing_GitHub_Windows_credential"
        return None, "GitHub_credential_format_unrecognized"
    finally:
        api.CredFree(pointer)


def git(*arguments, env=None, required=True):
    command = [str(GIT), "-c", "credential.helper=", "-c", f"core.hooksPath={ROOT / 'tools/no-hooks'}",
               "-c", "core.fsmonitor=false", *arguments]
    result = subprocess.run(command, cwd=ROOT, env=env, capture_output=True, text=True, timeout=40)
    if required and result.returncode:
        # Git's output can include credentials with some transports; keep errors bounded and secret-free.
        raise RuntimeError(f"Git command {arguments[0]} failed with code {result.returncode}")
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--start-sync", action="store_true")
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--verify-remote", action="store_true")
    args = parser.parse_args()
    if not (ROOT / ".git").exists():
        git("init", "-b", "main")
    git("config", "core.hooksPath", str(ROOT / "tools/no-hooks"))
    git("config", "core.fsmonitor", "false")
    git("config", "credential.helper", "")
    git("config", "core.autocrlf", "false")
    token, source = github_token()
    status = {"authenticated": False, "credential_source": source, "repository": "AUTHOR-HUYTKING"}
    env = os.environ.copy()
    if token:
        try:
            request = urllib.request.Request("https://api.github.com/user", headers={"Authorization": f"Bearer {token}", "User-Agent": "AUTHOR-HUYTKING", "Accept": "application/vnd.github+json"})
            with urllib.request.urlopen(request, timeout=20) as response:
                account = json.load(response)
            login = account["login"]
            status.update(authenticated=True, owner=login)
            env["GH_TOKEN"] = token
            env["GIT_CONFIG_COUNT"] = "1"
            env["GIT_CONFIG_KEY_0"] = "http.https://github.com/.extraHeader"
            env["GIT_CONFIG_VALUE_0"] = "AUTHORIZATION: basic " + base64.b64encode(f"x-access-token:{token}".encode()).decode()
            remote = f"https://github.com/{login}/AUTHOR-HUYTKING.git"
            existing = git("remote", "get-url", "origin", required=False)
            if existing.returncode:
                created = subprocess.run([str(GH), "repo", "create", "AUTHOR-HUYTKING", "--private"], cwd=ROOT, env=env, capture_output=True, timeout=40)
                # A pre-existing repository is checked through the authenticated API.
                view = subprocess.run([str(GH), "repo", "view", f"{login}/AUTHOR-HUYTKING", "--json", "nameWithOwner"], cwd=ROOT, env=env, capture_output=True, timeout=40)
                if view.returncode:
                    raise RuntimeError("Authenticated repository creation or access failed")
                git("remote", "add", "origin", remote)
            elif existing.stdout.strip() != remote:
                raise RuntimeError("Existing origin belongs to a different repository; preserved")
            git("config", "user.name", login)
            git("config", "user.email", f"{account['id']}+{login}@users.noreply.github.com")
            status["remote"] = remote
            status["repository_ready"] = True
        except (urllib.error.URLError, KeyError, RuntimeError, subprocess.TimeoutExpired):
            status["error"] = "GitHub authentication or repository access failed; no credentials logged"
    if not status.get("authenticated"):
        # A local automation identity is explicit, never attributed to a guessed account.
        git("config", "user.name", "AUTHOR-HUYTKING Agent")
        git("config", "user.email", "agent@author-huytking.invalid")
        status["error"] = status.get("error", "GitHub login unavailable within allowed storage; remote owner cannot be established")
    if args.verify_remote and status.get("repository_ready"):
        repository_info = subprocess.run([str(GH), "repo", "view", f"{status['owner']}/AUTHOR-HUYTKING", "--json", "nameWithOwner,visibility"], cwd=ROOT, env=env, capture_output=True, text=True, timeout=30)
        if repository_info.returncode == 0:
            status["visibility"] = json.loads(repository_info.stdout).get("visibility")
        remote_ref = git("ls-remote", "--exit-code", "origin", "refs/heads/main", env=env, required=False)
        local_ref = git("rev-parse", "HEAD", required=False)
        remote_hash = remote_ref.stdout.split()[0] if remote_ref.returncode == 0 and remote_ref.stdout.split() else None
        local_hash = local_ref.stdout.strip() if local_ref.returncode == 0 else None
        status.update(remote_head=remote_hash, local_head=local_hash, remote_matches=bool(remote_hash and remote_hash == local_hash))
    path = ROOT / "artifacts/github_status.json"
    path.write_text(json.dumps(status, indent=2), encoding="utf-8")
    print(json.dumps(status))
    if args.start_sync or args.once:
        command = ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ROOT / "tools/auto_push.ps1")]
        if args.once:
            command.append("-Once")
            return subprocess.run(command, cwd=ROOT, env=env).returncode
        # CREATE_NO_WINDOW is the native equivalent of Start-Process -WindowStyle Hidden.
        process = subprocess.Popen(command, cwd=ROOT, env=env, creationflags=0x08000000,
                                   stdout=(ROOT / "logs/sync_stdout.log").open("a"), stderr=(ROOT / "logs/sync_stderr.log").open("a"))
        print(json.dumps({"sync_pid": process.pid}))
    if args.verify_remote:
        return 0 if status.get("remote_matches") else 2
    return 0 if status.get("repository_ready") else 2


if __name__ == "__main__":
    sys.exit(main())
