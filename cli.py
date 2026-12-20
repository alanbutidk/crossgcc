"""
The CLI to crossGCC (linux-out on windows)
Copyright (c) 2026 Alan. All Rights Reserved.
"""

# pyright: reportAttributeAccessIssue=false

from getpass import getpass
from pathlib import Path

from arghandle import ArgHandle, ArgTypeError

from .color import Color
from .github_action_handler import (
    buildGcc,
    downloadArtifact,
    oauthLogin,
    storedToken,
    storeToken,
)
from .installer import installGcc, installLibc, uninstallGcc, uninstallLibc

c = Color()


def register(cli: ArgHandle) -> dict:
    ig_cmd = cli.RegisterCommand("install-gcc", "Install GCC")
    igl_cmd = cli.RegisterCommand("install-glibc", "Install glibc")
    iml_cmd = cli.RegisterCommand("install-musl", "Install musl")
    bcmd = cli.RegisterCommand("build-gcc", "Build gcc on github-actions")
    ug_cmd, ugl_cmd, uml_cmd = (
        cli.RegisterCommand("uninstall-gcc", "Uninstall GCC"),
        cli.RegisterCommand("uninstall-glibc", "Uninstall glibc"),
        cli.RegisterCommand("uninstall-musl", "Uninstall musl"),
    )

    ig_cmd.RegisterArg(
        ["--install-to", "-it"],
        Type=str,
        Type_ExitOnError=True,
        HelpMsg="Install GCC to (16.2.0)",
    )
    ig_cmd.RegisterArg(
        ["--arch", "-a"],
        Type=str,
        Type_ExitOnError=True,
        HelpMsg="Target arch: x86_64 (default), i686, aarch64, arm, riscv64",
    )
    igl_cmd.RegisterArg(
        ["--install-to", "-it"],
        Type=str,
        Type_ExitOnError=True,
        HelpMsg="Install glibc to (your GCC install folder).",
    )
    igl_cmd.RegisterArg(
        ["--install-version", "-iv"],
        Type=str,
        Type_ExitOnError=True,
        HelpMsg="Install glibc version (latest if omitted).",
    )
    iml_cmd.RegisterArg(
        ["--install-to", "-it"],
        Type=str,
        Type_ExitOnError=True,
        HelpMsg="Install musl to (your GCC install folder).",
    )
    iml_cmd.RegisterArg(
        ["--install-version", "-iv"],
        Type=str,
        Type_ExitOnError=True,
        HelpMsg="Install musl version (latest if omitted).",
    )
    ug_cmd.RegisterArg(
        ["--installed-loc", "-il"],
        Type=str,
        Type_ExitOnError=True,
        HelpMsg="Installed gcc to location",
    )
    ugl_cmd.RegisterArg(
        ["--installed-loc", "-il"],
        Type=str,
        Type_ExitOnError=True,
        HelpMsg="Installed glibc to location",
    )
    ugl_cmd.RegisterArg(
        ["--uninstall-version", "-uv"],
        Type=str,
        Type_ExitOnError=True,
        HelpMsg="Uninstall glibc version",
    )
    uml_cmd.RegisterArg(
        ["--installed-loc", "-il"],
        Type=str,
        Type_ExitOnError=True,
        HelpMsg="Installed musl to location",
    )
    uml_cmd.RegisterArg(
        ["--uninstall-version", "-uv"],
        Type=str,
        Type_ExitOnError=True,
        HelpMsg="Uninstall musl version",
    )
    bcmd.RegisterArg(
        ["-oauth", "--want-github-oauth-instead-of-keyring-token"],
        Type=bool,
        HelpMsg="Use OAuth instead of the keyring token (OAuth is also the fallback when no token is stored)",
    )
    bcmd.RegisterArg(
        ["-tkn-from-cli", "--token-from-cli-instead-of-keyring"],
        Type=str,
        Type_ExitOnError=True,
        HelpMsg="Use token provided with this cmd instead of default keyring approach",
    )
    bcmd.RegisterArg(
        ["-tkn", "--token-login"],
        Type=bool,
        HelpMsg="Prompt for a token, save it to the keyring and use it instead of OAuth",
    )
    bcmd.RegisterArg(
        ["-nd-artifact", "--no-download-artifact"],
        Type=bool,
        HelpMsg="Not download artifact to disk, instead just show the artifact links.",
    )
    bcmd.RegisterArg(
        ["--save-as"],
        Type=str,
        Type_ExitOnError=True,
        HelpMsg="Save downloaded artifact as this filename. With several artifacts: a name ending in .zip becomes a prefix (name-<artifact>.zip), anything else is a folder.",
    )
    return {
        "install-gcc": ig_cmd,
        "install-glibc": igl_cmd,
        "install-musl": iml_cmd,
        "build-gcc": bcmd,
        "uninstall-gcc": ug_cmd,
        "uninstall-glibc": ugl_cmd,
        "uninstall-musl": uml_cmd,
    }


def val(arg):
    return getattr(arg, "value", None)


def need(cli: ArgHandle, arg, flag: str) -> str:
    value = val(arg)
    if not value:
        cli.ErrorArgPrint(f"Missing required flag {flag}")
    return value


def resolveToken(cli: ArgHandle, build) -> str:
    if val(build.oauth) and (val(build.tkn) or val(build.tkn_from_cli)):
        cli.ErrorArgPrint("Use either -oauth or a token flag, not both.")
    if val(build.oauth):
        return oauthLogin()
    if val(build.tkn_from_cli):
        return val(build.tkn_from_cli)
    if val(build.tkn):
        token = getpass("GitHub token: ").strip()
        if not token:
            cli.ErrorArgPrint("No token entered.")
        if not storeToken(token):
            print(
                f"{c.YELLOW}Could not save the token to the keyring (pip install keyring).{c.RESET}"
            )
        return token
    return storedToken() or oauthLogin()


def runBuild(cli: ArgHandle, build):
    token = resolveToken(cli, build)
    done = list(buildGcc(token))
    if val(build.nd_artifact):
        return

    save_as = val(build.save_as)
    if save_as and len(done) == 1:
        paths = [Path(save_as)]
    elif save_as and save_as.lower().endswith(".zip"):
        target = Path(save_as)
        paths = [target.with_name(f"{target.stem}-{d.name}.zip") for d in done]
    else:
        folder = Path(save_as) if save_as else Path.cwd()
        paths = [folder / f"{d.name}.zip" for d in done]

    for item, path in zip(done, paths):
        downloadArtifact(token, item, str(path))
        print(f"{c.GREEN}Saved {path}{c.RESET}")


def dispatch(cli: ArgHandle, cmds: dict):
    active = cli.ActiveCommand()
    cmd = cmds.get(active)

    match active:
        case "install-gcc":
            root = installGcc(
                need(cli, cmd.install_to, "--install-to"), val(cmd.arch) or "x86_64"
            )
            print(f"{c.GREEN}Installed to {root}{c.RESET}")
            print(f"{c.CYAN}Add {root / 'bin'} to your PATH.{c.RESET}")
        case "install-glibc" | "install-musl":
            name = active.removeprefix("install-")
            target = installLibc(
                name,
                need(cli, cmd.install_to, "--install-to"),
                val(cmd.install_version),
            )
            print(f"{c.GREEN}Installed {target.name}, gcc will pick up its headers.{c.RESET}")
        case "uninstall-gcc":
            root = uninstallGcc(need(cli, cmd.installed_loc, "--installed-loc"))
            print(f"{c.GREEN}Removed {root}{c.RESET}")
        case "uninstall-glibc" | "uninstall-musl":
            name = active.removeprefix("uninstall-")
            version = uninstallLibc(
                name,
                need(cli, cmd.installed_loc, "--installed-loc"),
                val(cmd.uninstall_version),
            )
            print(f"{c.GREEN}Removed {name} {version}{c.RESET}")
        case "build-gcc":
            runBuild(cli, cmd)
        case _:
            cli.ErrorArgPrint("No command given, use --help/-h for usage.")


def main() -> None:
    cli = ArgHandle("crossGCC", "v1.0.0")
    cli.PrintOnNoArgs("No flag/command provided. Invoke --help or -h for usage.")

    try:
        cmds = register(cli)
    except ArgTypeError as e:
        cli.ErrorArgPrint(str(e))
        return

    cli.HandleBasic()

    try:
        dispatch(cli, cmds)
    except KeyboardInterrupt:
        cli.ErrorArgPrint("Cancelled.")
    except (RuntimeError, OSError) as e:
        cli.ErrorArgPrint(str(e))