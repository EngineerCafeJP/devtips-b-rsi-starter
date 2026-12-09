"""Install pinned workshop harnesses below the checkout's private directory."""

from __future__ import annotations

import argparse
import contextlib
from datetime import date
import hashlib
import json
import os
from pathlib import Path, PurePosixPath, PureWindowsPath
import platform
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import time
from urllib.parse import urlsplit
import zipfile

from _harness import build_command, isolated_environment, resolve_entry


ROOT = Path(__file__).resolve().parents[1]
OPTIONAL = ("pi", "dsh", "hermes")
WINDOWS_SHARING_ERRORS = {5, 32, 33}
WINDOWS_SHARING_DELAYS = (0.2, 0.5, 1.0, 2.0, 4.0)


def version_number(version):
    return version.removeprefix("v")


def platform_key():
    machine = platform.machine().lower()
    if sys.platform == "darwin":
        return {"arm64": "macos-arm64", "x86_64": "macos-x86_64"}.get(machine)
    if sys.platform == "win32":
        native = os.environ.get("PROCESSOR_ARCHITEW6432", machine).lower()
        return {"arm64": "windows-arm64", "amd64": "windows-x64"}.get(native)
    if sys.platform == "linux":
        return {"x86_64": "linux-x64", "aarch64": "linux-arm64"}.get(machine)
    return None


def path_stat(path):
    try:
        return path.lstat()
    except FileNotFoundError:
        return None


def is_redirected(info):
    return stat.S_ISLNK(info.st_mode) or (
        getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )


def private_directory(path):
    path.mkdir(mode=0o700, exist_ok=True)
    info = path.lstat()
    if is_redirected(info) or not stat.S_ISDIR(info.st_mode):
        raise ValueError(f"隔離ディレクトリとして使えません: {path}")
    return path


def regular_file(path):
    info = path_stat(path)
    return info and stat.S_ISREG(info.st_mode) and not is_redirected(info)


@contextlib.contextmanager
def setup_lock(local):
    path = local / "setup.lock"
    if path_stat(path) and not regular_file(path):
        raise ValueError(f"セットアップロックを開けません: {path}")
    flags = os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0)
    with os.fdopen(os.open(path, flags, 0o600), "r+b") as lock:
        try:
            if os.name == "nt":
                import msvcrt

                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise ValueError("別のセットアップを実行中です。終了後に再実行してください。") from exc
        yield


def tidy_workshop(home, skip):
    workshop = home / "opencode-workshop"
    info = path_stat(workshop)
    if skip or info is None:
        return
    if is_redirected(info) or not stat.S_ISDIR(info.st_mode):
        print(f"第1回フォルダの退避を省略します（通常のディレクトリではありません）: {workshop}")
        return
    resolved = workshop.resolve()
    if ROOT.resolve().is_relative_to(resolved) or Path.cwd().resolve().is_relative_to(resolved):
        print("第1回フォルダ内で作業中のため、退避・削除せずセットアップを続けます。")
        return
    if not sys.stdin.isatty():
        print(f"第1回フォルダを保持します（非対話実行）: {workshop}")
        return

    print(f"第1回の作業フォルダ: {workshop}")
    print("  1. バックアップ退避\n  2. 完全削除\n  3. スキップ（既定）")
    while True:
        try:
            choice = input("選択 [3]: ").strip() or "3"
        except EOFError:
            return
        if choice in {"1", "2", "3"}:
            break
        print("1、2、3 のいずれかを入力してください。")

    if choice == "3":
        return
    if choice == "2":
        try:
            confirmed = input(f"{workshop} とその内容を完全削除します。続けるには DELETE と入力: ")
        except EOFError:
            return
        if confirmed.strip() != "DELETE":
            print("削除を取り消しました。")
            return

    current = path_stat(workshop)
    if current is None or is_redirected(current) or not os.path.samestat(info, current):
        raise ValueError(f"確認中に第1回フォルダが変更されました: {workshop}")
    if choice == "2":
        shutil.rmtree(workshop)
        print(f"削除: {workshop}")
        return

    base = home / f"opencode-workshop-session1-backup-{date.today():%Y%m%d}"
    backup = base
    number = 1
    while path_stat(backup) is not None:
        number += 1
        backup = base.with_name(f"{base.name}-{number}")
    try:
        workshop.rename(backup)
    except PermissionError:
        print("第1回フォルダが使用中、または退避権限がないため、元の場所に残してセットアップを続けます。")
        return
    print(f"バックアップ: {backup}")


def asset_for(spec, key):
    asset = spec["platforms"].get(key)
    if not asset or not asset.get("url"):
        raise ValueError(f"{key} 用の配布物がありません。{spec.get('notes', '')}")
    return asset


def sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as contents:
        for chunk in iter(lambda: contents.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def download_asset(asset, downloads):
    url = asset["url"]
    parts = urlsplit(url)
    if parts.scheme != "https" or not parts.hostname or parts.username or parts.password:
        raise ValueError(f"HTTPS の配布URLが必要です: {url}")
    expected = (asset.get("sha256") or "").removeprefix("sha256:").lower()
    if expected and not re.fullmatch(r"[0-9a-f]{64}", expected):
        raise ValueError(f"SHA-256 の書式が不正です: {url}")
    key = expected or hashlib.sha256(url.encode()).hexdigest()
    filename = re.sub(r"[^a-zA-Z0-9_.-]", "_", PurePosixPath(parts.path).name)
    saved = downloads / f"{key}-{filename}"
    if path_stat(saved) and not regular_file(saved):
        raise ValueError(f"配布物の保存先を使えません: {saved}")
    if expected and saved.is_file() and sha256(saved) == expected:
        print(f"検証済みキャッシュ: {filename}", flush=True)
        return saved

    print(f"取得: {url}", flush=True)
    with tempfile.TemporaryDirectory(dir=downloads) as temp:
        part = Path(temp) / "download"
        curl = Path("/usr/bin/curl")
        if os.name == "nt":
            curl = Path(os.environ["SystemRoot"]) / "System32" / "curl.exe"
        result = subprocess.run(
            [str(curl), "-q", "--fail", "--silent", "--show-error", "--location",
             "--proto", "=https", "--proto-redir", "=https", "--retry", "2",
             "--connect-timeout", "30", "--max-time", "900", "--output", str(part), url],
            check=False,
        )
        if result.returncode:
            raise ValueError(f"配布物の取得に失敗しました（curl {result.returncode}）: {url}")
        if expected and sha256(part) != expected:
            raise ValueError(f"SHA-256 が一致しません: {filename}")
        if not expected:
            print(f"警告: SHA-256 未収録の配布物です: {filename}", file=sys.stderr)
        part.replace(saved)
    return saved


def windows_reserved(part):
    checker = getattr(os.path, "isreserved", None)
    if checker is not None:
        return checker(part)
    return PureWindowsPath(part).is_reserved()


def archive_path(base, name):
    relative = PurePosixPath(name)
    if relative.is_absolute() or not relative.parts or ".." in relative.parts or "\\" in name:
        raise ValueError(f"アーカイブの相対パスが不正です: {name}")
    if os.name == "nt" and any(
        ":" in part or part.endswith((".", " ")) or windows_reserved(part)
        for part in relative.parts
    ):
        raise ValueError(f"Windows のアーカイブパスが不正です: {name}")
    return base.joinpath(*relative.parts)


def extract_file(destination, contents, mode):
    destination.parent.mkdir(parents=True, exist_ok=True)
    with destination.open("xb") as output:
        shutil.copyfileobj(contents, output, length=1024 * 1024)
    if os.name != "nt" and mode & 0o111:
        destination.chmod(0o700)


def unpack(archive, target, kind):
    target.mkdir()
    if kind == "binary_zip":
        with zipfile.ZipFile(archive) as contents:
            for item in contents.infolist():
                destination = archive_path(target, item.filename)
                mode = item.external_attr >> 16
                if stat.S_ISLNK(mode):
                    continue
                if item.is_dir():
                    destination.mkdir(parents=True, exist_ok=True)
                else:
                    with contents.open(item) as entry:
                        extract_file(destination, entry, mode)
        return
    if kind == "binary_tar":
        with tarfile.open(archive, "r:*") as contents:
            for item in contents:
                # Links are unnecessary because entry points are resolved explicitly.
                if not (item.isdir() or item.isfile()):
                    continue
                if item.isdir() and item.name in {".", "./"}:
                    continue
                destination = archive_path(target, item.name)
                if item.isdir():
                    destination.mkdir(parents=True, exist_ok=True)
                else:
                    with contents.extractfile(item) as entry:
                        extract_file(destination, entry, item.mode)
        return
    raise ValueError(f"未対応のアーカイブ形式です: {kind}")


def unpack_binary(spec, asset, target, downloads):
    kind = asset.get("install_type", spec["install_type"])
    unpack(download_asset(asset, downloads), target, kind)
    executable = archive_path(target, asset["executable"])
    if not regular_file(executable):
        raise ValueError(f"配布物に実行ファイルがありません: {asset['executable']}")
    if os.name != "nt":
        executable.chmod(0o700)
    return executable


def run_install(command, cwd, env):
    result = subprocess.run([str(arg) for arg in command], cwd=cwd, env=env, check=False)
    if result.returncode:
        raise ValueError(f"{Path(command[0]).name} のインストール処理が終了コード {result.returncode} で失敗しました。")


def env_with_tools(root, name, tools_directory):
    env = isolated_environment(root, name)
    env["PATH"] = os.pathsep.join((str(tools_directory), env["PATH"]))
    # The installer only needs public package downloads. Keep model credentials out.
    for var in tuple(env):
        if var.endswith(("_KEY", "_TOKEN", "_SECRET", "_PASSWORD")):
            del env[var]
    return env


def install_npm(name, spec, asset, runtime, key, stage, downloads):
    node_asset = asset_for(runtime, key)
    node = unpack_binary(runtime, node_asset, stage / "runtime", downloads)
    if node_asset.get("npm_cli"):
        npm = archive_path(stage / "runtime", node_asset["npm_cli"])
    else:
        npm_modules = node.parent if os.name == "nt" else node.parent.parent / "lib"
        npm = npm_modules / "node_modules" / "npm" / "bin" / "npm-cli.js"
    if not regular_file(npm):
        raise ValueError(f"固定の Node.js 配布物から npm を読み込めません: {npm}")

    env = env_with_tools(ROOT, name, node.parent)
    packages = stage / "packages"
    packages.mkdir()
    archive = download_asset(asset, downloads)
    run_install(
        [node, npm, "install", "--prefix", packages, "--ignore-scripts", "--no-audit", "--no-fund",
         "--prefer-offline", "--no-update-notifier",
         "--cache", Path(env["XDG_CACHE_HOME"]) / "npm", "--registry", "https://registry.npmjs.org/",
         "--userconfig", stage / "user.npmrc", "--globalconfig", stage / "global.npmrc", archive],
        packages, env,
    )
    package = archive_path(packages / "node_modules", spec["package"])
    metadata = json.loads((package / "package.json").read_text(encoding="utf-8"))
    bin_entry = metadata["bin"]
    if isinstance(bin_entry, dict):
        bin_entry = bin_entry[name]
    script = archive_path(package, bin_entry)
    if not regular_file(script):
        raise ValueError(f"npm パッケージにCLIがありません: {script}")
    return [node, script]


def hermes_source(source, configured):
    if configured:
        candidates = [archive_path(source, configured)]
    else:
        candidates = [source, *(path for path in source.iterdir() if path.is_dir())]
    projects = [path for path in candidates if (path / "pyproject.toml").is_file() and (path / "uv.lock").is_file()]
    if len(projects) != 1:
        raise ValueError("Hermes の配布物から固定済みの Python プロジェクトを特定できません。")
    return projects[0]


def install_hermes(name, spec, asset, runtime, key, stage, downloads):
    uv = unpack_binary(runtime, asset_for(runtime, key), stage / "runtime", downloads)
    unpack(download_asset(asset, downloads), stage / "source", "binary_tar")
    source = hermes_source(stage / "source", asset.get("source_directory"))
    env = env_with_tools(ROOT, name, uv.parent)
    local = ROOT / ".local-env"
    venv = stage / "venv"
    env.update({
        "GIT_CEILING_DIRECTORIES": str(stage),
        "UV_CACHE_DIR": str(local / "cache" / "uv"),
        "UV_PYTHON_INSTALL_DIR": str(local / "installs" / "python"),
        "UV_PYTHON_BIN_DIR": str(stage / "python-bin"),
        "UV_PROJECT_ENVIRONMENT": str(venv),
        "UV_LINK_MODE": "copy",
        "UV_NO_PROGRESS": "1",
    })
    # Freeze the upstream lock and keep the venv at its final absolute path.
    python_version = spec.get("python_version", "3.14")
    run_install(
        [uv, "--no-config", "sync", "--frozen", "--no-dev", "--managed-python",
         "--python", python_version], source, env,
    )
    python = venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    run_install(
        [python, "-E", "-s", "-B", source / "scripts" / "write_install_stamp.py",
         "--output", source / "install-stamp.json", "--commit", spec["commit"],
         "--base-version", version_number(spec["version"]), "--distance", "0",
         "--source", "local", "--update-mechanism", "external"], source, env,
    )
    command = venv / ("Scripts/hermes.exe" if os.name == "nt" else "bin/hermes")
    if not regular_file(command):
        raise ValueError(f"Hermes CLI が見つかりません: {command}")
    return [command]


class SetupRecoveryRequired(OSError):
    """Preserve the stage if the old installation could not be restored."""


def retry_windows_sharing(operation, *args, **kwargs):
    # An executable can still be mapped by a scanner or exiting process.
    # Never kill processes, change Windows security settings, or retry arbitrary errors.
    for delay in (*WINDOWS_SHARING_DELAYS, None):
        try:
            return operation(*args, **kwargs)
        except OSError as error:
            if getattr(error, "winerror", None) not in WINDOWS_SHARING_ERRORS or delay is None:
                raise
            time.sleep(delay)


def publish_windows_opencode(binary, executable, pending, receipt, stage):
    previous = None
    if path_stat(executable) is not None:
        if not regular_file(executable):
            raise ValueError(f"OpenCode の更新先が通常のファイルではありません: {executable}")
        previous = stage / "previous-opencode.exe"
        retry_windows_sharing(shutil.copy2, executable, previous)

    retry_windows_sharing(binary.replace, executable)
    try:
        retry_windows_sharing(pending.replace, receipt)
    except OSError:
        # A locked receipt must not leave the previous binary paired with a different receipt.
        try:
            if previous is not None:
                retry_windows_sharing(previous.replace, executable)
            else:
                retry_windows_sharing(executable.unlink)
        except OSError as error:
            raise SetupRecoveryRequired(
                f"既存 OpenCode の復元がブロックされました。復旧用ファイルを保持しました: {stage}"
            ) from error
        raise


def verify_version(root, name, entry, expected):
    command = build_command(name, [str(arg) for arg in entry], ["--version"])
    result = retry_windows_sharing(
        subprocess.run, command, cwd=root, env=isolated_environment(root, name), capture_output=True,
        text=True, encoding="utf-8", errors="replace", timeout=45,
    )
    version_line = re.compile(rf"(?im)^\s*(?:{name}(?:\s+agent)?\s+)?v?{re.escape(expected)}(?:\s|$)")
    if result.returncode or not version_line.search(result.stdout):
        observed = (result.stdout.strip() or result.stderr.strip() or "出力なし").splitlines()[0][:240]
        raise ValueError(f"{name} のバージョン確認に失敗しました（期待 {expected}、実際 {observed}）")


def installed_entry(name, receipt, expected, key):
    if not regular_file(receipt):
        return None
    previous = json.loads(receipt.read_text(encoding="utf-8"))
    if previous.get("version") != expected or previous.get("platform") != key:
        print(f"警告: {name} {previous.get('version', '不明')} を {expected} に差し替えます。", file=sys.stderr)
        return None
    try:
        entry = resolve_entry(ROOT, name)
        verify_version(ROOT, name, entry, expected)
        return entry
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        print(f"警告: {name} の既存ファイルを再導入します。{exc}", file=sys.stderr)
        return None


def install_one(name, spec, runtime_specs, key, local, downloads):
    expected = version_number(spec["version"])
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+(?:[-+][a-zA-Z0-9.]+)?", expected):
        raise ValueError(f"{name} に固定バージョンが必要です: {spec['version']}")
    asset = asset_for(spec, key)
    receipt = local / "bin" / f"{name}.json"
    existing = installed_entry(name, receipt, expected, key)
    if existing:
        print(f"{name} {expected}  {existing[-1]}（再取得省略）")
        return

    stage = Path(tempfile.mkdtemp(prefix=f"{name}-{expected}-", dir=local / "installs"))
    installed = False
    keep_stage = False
    kind = asset.get("install_type", spec["install_type"])
    try:
        if kind in {"binary_zip", "binary_tar"}:
            entry = [unpack_binary(spec, asset, stage / "archive", downloads)]
        elif kind == "npm_local":
            entry = install_npm(name, spec, asset, runtime_specs[spec["runtime"]], key, stage, downloads)
        elif kind == "uv_local" and name == "hermes":
            entry = install_hermes(name, spec, asset, runtime_specs[spec["runtime"]], key, stage, downloads)
        else:
            raise ValueError(f"未対応のインストール形式です: {kind}")
        verify_version(ROOT, name, entry, expected)

        entrypoint = entry
        if name == "opencode":
            entrypoint = [local / "bin" / ("opencode.exe" if os.name == "nt" else "opencode")]
        receipt_data = {
            "version": expected,
            "platform": key,
            "argv": [path.relative_to(local).as_posix() for path in entrypoint],
        }
        pending = stage / "receipt.json"
        pending.write_text(json.dumps(receipt_data, indent=2) + "\n", encoding="utf-8")
        if name == "opencode" and os.name == "nt":
            publish_windows_opencode(entry[0], entrypoint[0], pending, receipt, stage)
        else:
            if name == "opencode":
                entry[0].replace(entrypoint[0])
            retry_windows_sharing(pending.replace, receipt)
        installed = True
        print(f"{name} {expected}  {entrypoint[-1]}")
    except SetupRecoveryRequired:
        keep_stage = True
        raise
    except OSError as error:
        if getattr(error, "winerror", None) in WINDOWS_SHARING_ERRORS:
            raise ValueError(
                "Windows が講座フォルダ内のファイルを使用中か、アクセスを許可しませんでした。"
                "講座の OpenCode を閉じ、しばらく待ってから同じセットアップを実行してください。"
                f"（WinError {error.winerror}）"
            ) from error
        raise
    finally:
        if not keep_stage and (name == "opencode" or not installed):
            try:
                retry_windows_sharing(shutil.rmtree, stage)
            except OSError:
                print(f"警告: 使用中の一時フォルダを保持しました: {stage}", file=sys.stderr)


def main():
    if sys.version_info < (3, 9):
        print("Python 3.9 以上が必要です。", file=sys.stderr)
        return 2
    parser = argparse.ArgumentParser(description=__doc__)
    optional = parser.add_mutually_exclusive_group()
    optional.add_argument("--with", dest="selected", metavar="pi,dsh,hermes", help="追加するハーネス")
    optional.add_argument("--all", action="store_true", help="すべてのハーネスを追加する")
    parser.add_argument("--skip-workshop", action="store_true", help="第1回の作業フォルダを保持する")
    args = parser.parse_args()
    requested = OPTIONAL if args.all else tuple(args.selected.split(",")) if args.selected else ()
    if set(requested) - set(OPTIONAL):
        parser.error("--with には pi,dsh,hermes の組み合わせを指定してください。")
    key = platform_key()
    if not key:
        parser.error(f"未対応のプラットフォームです: {sys.platform} / {platform.machine()}")

    try:
        manifest = json.loads((ROOT / "versions.json").read_text(encoding="utf-8"))
        local = private_directory(ROOT / ".local-env")
        with setup_lock(local):
            tidy_workshop(Path.home(), args.skip_workshop)
            for name in ("bin", "installs", "cache"):
                private_directory(local / name)
            downloads = private_directory(local / "cache" / "downloads")
            failures = []
            for name in ("opencode", *(option for option in OPTIONAL if option in requested)):
                try:
                    install_one(name, manifest[name], manifest.get("runtimes", {}), key, local, downloads)
                except (OSError, ValueError, KeyError, subprocess.TimeoutExpired, tarfile.TarError, zipfile.BadZipFile) as exc:
                    failures.append(name)
                    print(f"{name}: {exc}", file=sys.stderr)
                    if name == "opencode":
                        return 1
            print("ハーネスは .local-env/ 内に導入しました。グローバルの PATH とハーネス設定に変更はありません。")
            return 1 if failures else 0
    except (OSError, ValueError, KeyboardInterrupt) as exc:
        print(f"セットアップ中断: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
