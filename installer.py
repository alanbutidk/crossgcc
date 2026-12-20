import json
import os
import re
import shutil
import stat
import sys
import tarfile
import zipfile
from pathlib import Path

from requests import get

from .ui import c, downloadFile, spin

GCC_RELEASES_REPO = "alanbutidk/crossgcc-build-gcc"  # If you want to use your own releases, you change it to your repo (relative path)
PACKAGE_DIR = Path(__file__).resolve().parent
MANIFEST = "crossgcc.json"
SPECS_MARK = "# managed by crossGCC"

ARCH_TRIPLES = {
    "x86_64": {"glibc": "x86_64-linux-gnu", "musl": "x86_64-linux-musl"},
    "i686": {"glibc": "i686-linux-gnu", "musl": "i686-linux-musl"},
    "aarch64": {"glibc": "aarch64-linux-gnu", "musl": "aarch64-linux-musl"},
    "arm": {"glibc": "arm-linux-gnueabihf", "musl": "arm-linux-musleabihf"},
    "riscv64": {"glibc": "riscv64-linux-gnu", "musl": "riscv64-linux-musl"},
}
ARCH_ALIASES = {
    "amd64": "x86_64",
    "x64": "x86_64",
    "i386": "i686",
    "x86": "i686",
    "arm64": "aarch64",
    "armhf": "arm",
    "armv7": "arm",
}
MUSL_ARCH_DIRS = {
    "x86_64": "x86_64",
    "i686": "i386",
    "aarch64": "aarch64",
    "arm": "arm",
    "riscv64": "riscv64",
}


def normalizeArch(arch: str) -> str:
    arch = ARCH_ALIASES.get(arch.lower(), arch.lower())
    if arch not in ARCH_TRIPLES:
        raise RuntimeError(
            f"Unsupported arch '{arch}'. Choose one of: {', '.join(ARCH_TRIPLES)}"
        )
    return arch


def versionKey(version: str) -> tuple:
    return tuple(int(n) for n in re.findall(r"\d+", version))


def removeTree(path: Path):
    def force(func, p, _):
        os.chmod(p, stat.S_IWRITE)
        func(p)

    if sys.version_info >= (3, 12):
        shutil.rmtree(path, onexc=force)
    else:
        shutil.rmtree(path, onerror=force)


def loadManifest(root: Path) -> dict:
    data = json.loads((root / MANIFEST).read_text(encoding="utf-8"))
    libc = data.setdefault("libc", {})
    libc.setdefault("glibc", {})
    libc.setdefault("musl", {})
    return data


def saveManifest(root: Path, manifest: dict):
    (root / MANIFEST).write_text(json.dumps(manifest, indent=2), encoding="utf-8")


def findRoot(path: str) -> Path:
    p = Path(path).expanduser().resolve()
    if (p / MANIFEST).is_file():
        return p
    found = []
    if p.is_dir():
        found = [d for d in p.glob("gcc-linux-*") if (d / MANIFEST).is_file()]
    if len(found) == 1:
        return found[0]
    if not found:
        raise RuntimeError(f"No crossGCC install found at {p}")
    raise RuntimeError(
        "Several installs found, point at one: " + ", ".join(str(d) for d in found)
    )


def fetchReleaseAsset(arch: str) -> tuple[str, str]:
    resp = get(
        f"https://api.github.com/repos/{GCC_RELEASES_REPO}/releases/latest",
        headers={"Accept": "application/vnd.github+json"},
        timeout=30,
    )
    if resp.status_code == 404:
        raise RuntimeError(f"No releases found at github.com/{GCC_RELEASES_REPO}")
    resp.raise_for_status()
    data = resp.json()
    name = f"gcc-linux-{arch}-windows-x64.zip"
    for asset in data.get("assets", []):
        if asset["name"] == name:
            return data["tag_name"], asset["browser_download_url"]
    raise RuntimeError(f"Release {data['tag_name']} has no asset {name}")


def extractZip(archive: Path, dest: Path):
    with zipfile.ZipFile(archive) as z:
        z.extractall(dest)


def installGcc(install_to: str, arch: str) -> Path:
    arch = normalizeArch(arch)
    base = Path(install_to).expanduser().resolve()
    root = base / f"gcc-linux-{arch}"
    if root.exists():
        raise RuntimeError(f"{root} already exists. Uninstall it first.")

    tag, url = spin(
        lambda: fetchReleaseAsset(arch),
        f"{c.YELLOW}Looking up the latest release{c.RESET}",
    )
    base.mkdir(parents=True, exist_ok=True)
    archive = base / f"gcc-linux-{arch}-windows-x64.zip.part"
    try:
        downloadFile(url, str(archive), f"Downloading gcc-linux-{arch}")
        spin(
            lambda: extractZip(archive, base),
            f"{c.YELLOW}Extracting gcc-linux-{arch}{c.RESET}",
        )
    except BaseException:
        removeTree(root) if root.exists() else None
        raise
    finally:
        archive.unlink(missing_ok=True)

    if not (root / "bin").is_dir():
        removeTree(root)
        raise RuntimeError("Downloaded archive has an unexpected layout")

    saveManifest(
        root, {"arch": arch, "release": tag, "libc": {"glibc": {}, "musl": {}}}
    )
    return root


def pickRelease(name: str, version: str | None) -> dict:
    index = json.loads(
        (PACKAGE_DIR / f"index-{name}.json").read_text(encoding="utf-8-sig")
    )
    releases = index["releases"]
    latest = max(releases, key=lambda r: versionKey(r["version"]))
    if version is None:
        return latest
    for release in releases:
        if release["version"] == version:
            return release
    raise RuntimeError(
        f"{name} {version} is not in the index (latest is {latest['version']})"
    )


def pickDownload(release: dict) -> dict:
    downloads = release["downloads"]
    for kind in ("tar.xz", "tar.gz"):
        if kind in downloads:
            return downloads[kind]
    raise RuntimeError(f"No tarball listed for {release['version']}")


def wantedDirs(name: str, arch: str) -> list:
    if name == "glibc":
        return ["include"]
    return ["include", f"arch/{MUSL_ARCH_DIRS[arch]}", "arch/generic"]


def includeDirs(root: Path, name: str, arch: str, rel: str) -> list:
    base = root / rel
    dirs = [base / "include"]
    if name == "musl":
        dirs += [base / "arch" / MUSL_ARCH_DIRS[arch], base / "arch" / "generic"]
    return dirs


def extractSubset(archive: Path, target: Path, wanted: list):
    count = 0
    with tarfile.open(archive) as tar:
        for member in tar:
            if not member.isfile():
                continue
            parts = member.name.split("/", 1)
            if len(parts) < 2:
                continue
            rel = parts[1]
            if ".." in Path(rel).parts:
                continue
            if not any(rel.startswith(w + "/") for w in wanted):
                continue
            src = tar.extractfile(member)
            if src is None:
                continue
            dest = target / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            with src, open(dest, "wb") as out:
                shutil.copyfileobj(src, out)
            count += 1
    if not count:
        raise RuntimeError("Archive has no headers in the expected layout")


def writeSpecs(root: Path, manifest: dict):
    arch = manifest["arch"]
    for name in ("glibc", "musl"):
        triple = ARCH_TRIPLES[arch][name]
        installed = manifest["libc"].get(name, {})

        flags = []
        for ver in sorted(installed, key=versionKey, reverse=True):
            for d in includeDirs(root, name, arch, installed[ver]):
                text = d.as_posix()
                if " " in text:
                    raise RuntimeError(
                        f"gcc specs can't take a path with spaces: {text}. "
                        "Install crossGCC to a path without spaces."
                    )
                flags.append(f"-idirafter {text}")

        specs_dirs = [
            d for d in (root / "lib" / "gcc" / triple).glob("*") if d.is_dir()
        ]
        if flags and not specs_dirs:
            print(
                f"{c.YELLOW}Warning: no gcc lib dir for {triple} under {root}, "
                f"{name} headers were downloaded but gcc won't see them.{c.RESET}"
            )

        for d in specs_dirs:
            path = d / "specs"
            if flags:
                path.write_text(
                    f"{SPECS_MARK}\n*cpp:\n+ {' '.join(flags)}\n",
                    encoding="utf-8",
                    newline="\n",
                )
            elif path.is_file() and path.read_text(encoding="utf-8").startswith(
                SPECS_MARK
            ):
                path.unlink()


def installLibc(name: str, install_to: str, version: str | None) -> Path:
    root = findRoot(install_to)
    manifest = loadManifest(root)
    release = pickRelease(name, version)
    ver = release["version"]
    if ver in manifest["libc"][name]:
        raise RuntimeError(f"{name} {ver} is already installed")

    dl = pickDownload(release)
    libc_dir = root / "libc"
    libc_dir.mkdir(exist_ok=True)
    archive = libc_dir / (dl["file"] + ".part")
    target = libc_dir / f"{name}-{ver}"
    try:
        downloadFile(dl["url"], str(archive), f"Downloading {dl['file']}")
        spin(
            lambda: extractSubset(archive, target, wantedDirs(name, manifest["arch"])),
            f"{c.YELLOW}Extracting {name} {ver} headers{c.RESET}",
        )
    except BaseException:
        if target.exists():
            removeTree(target)
        raise
    finally:
        archive.unlink(missing_ok=True)

    manifest["libc"][name][ver] = f"libc/{name}-{ver}"
    writeSpecs(root, manifest)
    saveManifest(root, manifest)
    return target


def uninstallGcc(installed_loc: str) -> Path:
    root = findRoot(installed_loc)
    removeTree(root)
    return root


def uninstallLibc(name: str, installed_loc: str, version: str | None) -> str:
    root = findRoot(installed_loc)
    manifest = loadManifest(root)
    installed = manifest["libc"][name]
    if version is None:
        if len(installed) != 1:
            have = ", ".join(installed) or "none"
            raise RuntimeError(f"Pass --uninstall-version. Installed {name}: {have}")
        version = next(iter(installed))
    if version not in installed:
        have = ", ".join(installed) or "none"
        raise RuntimeError(f"{name} {version} is not installed. Installed: {have}")

    target = root / installed[version]
    if target.exists():
        removeTree(target)
    del installed[version]
    writeSpecs(root, manifest)
    saveManifest(root, manifest)
    return version
