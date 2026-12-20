"""
Responsible for running build actions in your account.
Provides buildGcc().

Copyright (c) 2026 Alan. All Rights Reserved.
"""

from base64 import b64encode
from os import walk
from os.path import abspath, dirname, join, relpath
from select import select
from sys import stdin
from time import sleep, time
from typing import Iterator, NamedTuple

from requests import get, patch, post

from .ui import c, downloadFile, spin

try:
    import msvcrt
except ImportError:
    msvcrt = None

CLIENT_ID = "Iv23liGkaSgsobJkzEO7"
APP_ID = 6117266
REPO_NAME = "crossgcc-build-gcc"
WORKFLOW_FILE = "build-gcc.yml"
INTERMEDIATE_PREFIX = "tc-"
SOURCE_DIR = join(dirname(abspath(__file__)), "build-gcc")

KEYRING_SERVICE = "crossGCC"
KEYRING_USER = "github-token"

AUTH_HEADERS = {"Accept": "application/json"}
API = "https://api.github.com"


class BuildDone(NamedTuple):
    artifact_link: str
    name: str = ""
    artifact_id: int = 0
    repo: str = ""


def api_headers(token: str) -> dict:
    return {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }


def storedToken() -> str | None:
    try:
        import keyring

        return keyring.get_password(KEYRING_SERVICE, KEYRING_USER)
    except Exception:
        return None


def storeToken(token: str) -> bool:
    try:
        import keyring

        keyring.set_password(KEYRING_SERVICE, KEYRING_USER, token)
        return True
    except Exception:
        return False


def requestDeviceCode() -> dict:
    resp = post(
        "https://github.com/login/device/code",
        headers=AUTH_HEADERS,
        data={"client_id": CLIENT_ID},
    )
    resp.raise_for_status()
    data = resp.json()
    if "device_code" not in data:
        raise RuntimeError(f"Failed to get device code: {data}")
    return data


def enterPressed() -> bool:
    if msvcrt:
        pressed = False
        while msvcrt.kbhit():
            if msvcrt.getwch() in ("\r", "\n"):
                pressed = True
        return pressed
    ready, _, _ = select([stdin], [], [], 0)
    if ready:
        stdin.readline()
        return True
    return False


def pollForToken(device: dict, status: dict | None = None) -> str:
    interval = device.get("interval", 5)
    deadline = time() + device.get("expires_in", 900)
    next_poll = time() + interval

    while time() < deadline:
        if time() < next_poll and not enterPressed():
            sleep(0.1)
            continue

        resp = post(
            "https://github.com/login/oauth/access_token",
            headers=AUTH_HEADERS,
            data={
                "client_id": CLIENT_ID,
                "device_code": device["device_code"],
                "grant_type": "urn:ietf:params:oauth:grant-type:device_code",
            },
        )
        data = resp.json()
        if status is not None:
            status["last"] = time()
            status["checks"] += 1
        if "access_token" in data:
            return data["access_token"]
        err = data.get("error")
        if err == "slow_down":
            interval = data.get("interval", interval + 5)
        elif err != "authorization_pending":
            raise RuntimeError(f"Auth failed: {data}")
        next_poll = time() + interval

    raise RuntimeError("Device code expired before authorization")


def oauthLogin() -> str:
    device = spin(
        requestDeviceCode,
        f"{c.YELLOW}Requesting github for oauth. Please wait.{c.RESET}",
    )
    print(
        f"{c.CYAN}Please follow these steps:\n"
        f"1. Go to {device['verification_uri']}.\n"
        f"2. Enter code {device['user_code']}{c.RESET}"
    )
    status = {"last": None, "checks": 0}

    def waitMsg() -> str:
        tail = ""
        if status["last"] is not None:
            ago = int(time() - status["last"])
            tail = f" | check #{status['checks']} {ago}s ago: not yet"
        return f"{c.YELLOW}Waiting for GitHub (Enter = check now){tail}{c.RESET}"

    return spin(lambda: pollForToken(device, status), waitMsg)


def createRepo(token: str) -> dict:
    headers = api_headers(token)
    resp = post(
        f"{API}/user/repos",
        headers=headers,
        json={
            "name": REPO_NAME,
            "description": "Auto-created repo by crossgcc to run build workflow",
            "private": False,
            "auto_init": True,
        },
    )
    if resp.status_code == 422:
        user = get(f"{API}/user", headers=headers)
        user.raise_for_status()
        existing = get(
            f"{API}/repos/{user.json()['login']}/{REPO_NAME}", headers=headers
        )
        existing.raise_for_status()
        return existing.json()
    resp.raise_for_status()
    return resp.json()


def collectFiles(src_dir: str) -> list:
    files = []
    for root, dirs, names in walk(src_dir):
        dirs[:] = [d for d in dirs if d not in (".git", "__pycache__")]
        for name in names:
            full = join(root, name)
            with open(full, "rb") as f:
                data = f.read()
            if name.endswith((".sh", ".yml", ".yaml", ".md")):
                data = data.replace(b"\r\n", b"\n")
            mode = "100755" if name.endswith(".sh") else "100644"
            files.append((relpath(full, src_dir).replace("\\", "/"), data, mode))
    return files


def pushSource(token: str, repo: dict, src_dir: str):
    headers = api_headers(token)
    base = f"{API}/repos/{repo['full_name']}/git"
    branch = repo["default_branch"]

    files = collectFiles(src_dir)
    if not any(path == f".github/workflows/{WORKFLOW_FILE}" for path, _, _ in files):
        raise RuntimeError(f"Missing .github/workflows/{WORKFLOW_FILE} in {src_dir}")

    tree = []
    for path, data, mode in files:
        resp = post(
            f"{base}/blobs",
            headers=headers,
            json={"content": b64encode(data).decode(), "encoding": "base64"},
        )
        resp.raise_for_status()
        tree.append(
            {"path": path, "mode": mode, "type": "blob", "sha": resp.json()["sha"]}
        )

    head = get(f"{base}/ref/heads/{branch}", headers=headers)
    head.raise_for_status()
    parent = head.json()["object"]["sha"]

    tree_resp = post(f"{base}/trees", headers=headers, json={"tree": tree})
    tree_resp.raise_for_status()

    commit = post(
        f"{base}/commits",
        headers=headers,
        json={
            "message": "Upload crossgcc build sources",
            "tree": tree_resp.json()["sha"],
            "parents": [parent],
        },
    )
    commit.raise_for_status()

    ref = patch(
        f"{base}/refs/heads/{branch}",
        headers=headers,
        json={"sha": commit.json()["sha"], "force": True},
    )
    ref.raise_for_status()


def latestRunId(token: str, repo: dict) -> int:
    resp = get(
        f"{API}/repos/{repo['full_name']}/actions/runs",
        headers=api_headers(token),
        params={"event": "workflow_dispatch", "per_page": 1},
    )
    resp.raise_for_status()
    runs = resp.json().get("workflow_runs", [])
    return runs[0]["id"] if runs else 0


def dispatchWorkflow(token: str, repo: dict) -> int:
    headers = api_headers(token)
    before = latestRunId(token, repo)
    url = (
        f"{API}/repos/{repo['full_name']}/actions/workflows/{WORKFLOW_FILE}/dispatches"
    )

    for _ in range(10):
        resp = post(url, headers=headers, json={"ref": repo["default_branch"]})
        if resp.status_code == 204:
            break
        if resp.status_code != 404:
            resp.raise_for_status()
        sleep(2)
    else:
        raise RuntimeError("Workflow never became dispatchable")

    for _ in range(30):
        sleep(2)
        runs = (
            get(
                f"{API}/repos/{repo['full_name']}/actions/runs",
                headers=headers,
                params={"event": "workflow_dispatch", "per_page": 5},
            )
            .json()
            .get("workflow_runs", [])
        )
        fresh = [r for r in runs if r["id"] > before]
        if fresh:
            return fresh[0]["id"]
    raise RuntimeError("Dispatched run never showed up")


def waitForRun(token: str, repo: dict, run_id: int) -> dict:
    headers = api_headers(token)
    while True:
        resp = get(
            f"{API}/repos/{repo['full_name']}/actions/runs/{run_id}", headers=headers
        )
        resp.raise_for_status()
        run = resp.json()
        if run["status"] == "completed":
            return run
        sleep(5)


def fetchArtifacts(token: str, repo: dict, run_id: int) -> list:
    resp = get(
        f"{API}/repos/{repo['full_name']}/actions/runs/{run_id}/artifacts",
        headers=api_headers(token),
        params={"per_page": 100},
    )
    resp.raise_for_status()
    return resp.json().get("artifacts", [])


def downloadArtifact(token: str, done: BuildDone, dest: str):
    url = f"{API}/repos/{done.repo}/actions/artifacts/{done.artifact_id}/zip"
    downloadFile(url, dest, f"Downloading {done.name}", api_headers(token))


def buildGcc(token: str, src_dir: str = SOURCE_DIR) -> Iterator[BuildDone]:
    repo = spin(
        lambda: createRepo(token),
        f"{c.YELLOW}Please wait for crossgcc to create repo named '{REPO_NAME}'{c.RESET}",
    )
    spin(
        lambda: pushSource(token, repo, src_dir),
        f"{c.YELLOW}Uploading build-gcc to {repo['full_name']}{c.RESET}",
    )
    run_id = spin(
        lambda: dispatchWorkflow(token, repo),
        f"{c.YELLOW}Starting build{c.RESET}",
    )
    run = spin(
        lambda: waitForRun(token, repo, run_id),
        f"{c.YELLOW}Building GCC, this takes a while{c.RESET}",
    )

    if run["conclusion"] != "success":
        raise RuntimeError(f"Build {run['conclusion']}: {run['html_url']}")

    artifacts = spin(
        lambda: fetchArtifacts(token, repo, run_id),
        f"{c.YELLOW}Fetching artifacts{c.RESET}",
    )
    artifacts = [a for a in artifacts if not a["name"].startswith(INTERMEDIATE_PREFIX)]
    if not artifacts:
        raise RuntimeError(
            f"Build succeeded but uploaded no artifacts: {run['html_url']}"
        )

    for art in artifacts:
        link = f"https://github.com/{repo['full_name']}/actions/runs/{run_id}/artifacts/{art['id']}"
        print(f"{c.CYAN}{art['name']}: {link}{c.RESET}")
        yield BuildDone(link, art["name"], art["id"], repo["full_name"])

