"""Unit tests for the one-command installer (install.sh).

Run without network access and without touching the real user HOME: every
test sources install.sh inside a throwaway bash with a stubbed environment
and PATH shims for external tools (xdg-mime). The pacman/podman/kde paths
exercise no privileged actions here; the full pacman -U flow is covered by
the Arch-container integration job in .github/workflows/installer-tests.yml.
"""
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "install.sh"

ALL_MIMES = [
    "application/vnd.debian.binary-package",
    "application/x-deb",
    "application/x-rpm",
    "application/vnd.flatpak",
    "application/vnd.flatpak.ref",
    "application/vnd.flatpak.repo",
    "application/vnd.appimage",
    "application/x-iso9660-appimage",
    "application/x-quickdrop-appimage",
]


def run_sourced(snippet, env_extra=None, home=None, path_prepend=None):
    """Run `bash -c 'source install.sh; <snippet>'` and return (rc, out, err)."""
    env = os.environ.copy()
    home = home or tempfile.mkdtemp(prefix="appinstall-inst-tests-")
    env["HOME"] = str(home)
    # Keep test output deterministic and never let tests touch the real user
    # desktop configuration via XDG overrides.
    env["XDG_DATA_HOME"] = str(Path(home) / ".local" / "share")
    env["XDG_CONFIG_HOME"] = str(Path(home) / ".config")
    # U-F6: the harness represents the test/CI context, where the release-source
    # test hooks are permitted. Production runs never set this (see
    # test_test_hooks_are_inert_without_the_gate).
    env["APPINSTALL_TEST_HOOKS"] = "1"
    if path_prepend:
        env["PATH"] = str(path_prepend) + os.pathsep + env["PATH"]
    if env_extra:
        env.update(env_extra)
    proc = subprocess.run(
        ["bash", "-c", f"source '{SCRIPT}'; {snippet}"],
        capture_output=True, text=True, env=env, timeout=120,
    )
    return proc.returncode, proc.stdout, proc.stderr


def write_os_release(tmp, content):
    f = Path(tmp) / "os-release"
    f.write_text(content)
    return str(f)


class ArchitectureTests(unittest.TestCase):
    def test_native_architectures_are_accepted(self):
        for arch in ('x86_64', 'aarch64'):
            with self.subTest(arch=arch):
                rc, out, _ = run_sourced(
                    f"if supported_arch {arch}; then echo yes; else echo no; fi")
                self.assertEqual(rc, 0)
                self.assertIn('yes', out)

    def test_other_architectures_are_refused(self):
        for arch in ('i686', 'armv7l', 'riscv64', 'ppc64le'):
            with self.subTest(arch=arch):
                rc, out, _ = run_sourced(
                    f"if supported_arch {arch}; then echo yes; else echo no; fi")
                self.assertIn('no', out)

    def test_defaults_to_detected_host_architecture(self):
        shim = Path(tempfile.mkdtemp())
        (shim / 'uname').write_text('#!/bin/sh\necho aarch64\n')
        (shim / 'uname').chmod(0o755)
        rc, out, _ = run_sourced(
            "if supported_arch; then echo yes; else echo no; fi", path_prepend=shim)
        self.assertIn('yes', out)


class UpdateErrorMarkerTests(unittest.TestCase):
    def test_api_get_emits_actionable_network_marker(self):
        rc, out, err = run_sourced("""
            curl() { return 7; }
            api_get /releases/latest
        """)
        self.assertEqual(rc, 4)
        self.assertIn('APPINSTALL_UPDATE_ERROR=network:', err)
        self.assertIn('proxy', err.lower())


class TestHookGateTests(unittest.TestCase):
    """U-F6: the release-source test hooks are inert without the gate."""

    def test_test_hooks_are_inert_without_the_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "releases.json"
            path.write_text("{}")
            rc, out, err = run_sourced(
                'printf "%s|%s" "$TEST_RELEASES_JSON" "$TEST_OS_RELEASE"',
                env_extra={"APPINSTALL_TEST_HOOKS": "0",
                           "APPINSTALL_TEST_RELEASES_JSON": str(path),
                           "APPINSTALL_TEST_OS_RELEASE": str(path)})
            self.assertEqual(rc, 0, err)
            self.assertEqual(out.strip(), "|")

    def test_test_hooks_active_with_the_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "releases.json"
            path.write_text("{}")
            rc, out, err = run_sourced(
                'printf "%s" "$TEST_RELEASES_JSON"',
                env_extra={"APPINSTALL_TEST_HOOKS": "1",
                           "APPINSTALL_TEST_RELEASES_JSON": str(path)})
            self.assertEqual(rc, 0, err)
            self.assertEqual(out.strip(), str(path))

class UninstallCompatibilityTests(unittest.TestCase):
    def test_uninstall_continues_with_older_helper(self):
        rc, out, err = run_sourced("""
            installed_version() { printf '1.9.3-1\n'; }
            python3() { printf 'usage: launch_monitor [--restore-launchers]\n'; }
            run_root() { printf 'ROOT:%s\n' "$*"; }
            ask() { return 0; }
            log_write() { :; }
            uninstall_flow arch
        """)
        self.assertEqual(rc, 0, err)
        self.assertIn('Installed helper has no launcher-detach support', out)
        self.assertIn('ROOT:pacman -R abood-appinstall', out)

class PackageCollisionTests(unittest.TestCase):
    def test_arch_version_requires_exact_owner_and_upstream(self):
        for owner, url, expected in (
            ("appinstall", "https://github.com/aboodmohd/-AppInstall", ""),
            ("abood-appinstall", "https://github.com/LukasYTTT/appinstaller", ""),
            ("abood-appinstall", "https://github.com/aboodmohd/-AppInstall:other", ""),
            ("abood-appinstall", "https://github.com/aboodmohd/-AppInstall", "1.9.0-1"),
        ):
            with self.subTest(owner=owner, url=url), tempfile.TemporaryDirectory() as tmp:
                rc, out, err = run_sourced("""
                    pacman() {
                        case "$*" in
                            '-Qoq -- /usr/bin/abood-appinstall') echo "$TEST_OWNER" ;;
                            '-Qi abood-appinstall') printf 'Version : 1.9.0-1\\nURL : %s\\n' "$TEST_URL" ;;
                            *) return 1 ;;
                        esac
                    }
                    installed_version arch
                """, home=tmp, env_extra={"TEST_OWNER": owner, "TEST_URL": url})
                self.assertEqual((rc, out.strip()), (0, expected), err)

    def test_yay_collision_is_not_compared_or_removed(self):
        with tempfile.TemporaryDirectory() as tmp:
            rc, out, err = run_sourced("""
                pacman() {
                    case "$*" in
                        '-Q appinstall') echo 'appinstall 2.0.8-1' ;;
                        '-Qi appinstall') echo 'URL : https://github.com/LukasYTTT/appinstaller' ;;
                        *) return 1 ;;
                    esac
                }
                ask() { return 0; }
                run_root() { echo WRONG_PACKAGE_REMOVAL; return 1; }
                printf 'version=<%s>\\n' "$(installed_version arch)"
                uninstall_flow arch
            """, home=tmp)
        self.assertEqual(rc, 0, err)
        self.assertIn("version=<>", out)
        self.assertNotIn("WRONG_PACKAGE_REMOVAL", out)


class DistroDetectionTests(unittest.TestCase):
    CASES = {
        "arch": ("arch", "ID=arch\n"),
        "cachyos": ("arch", "NAME=CachyOS Linux\nID=cachyos\nID_LIKE=arch\n"),
        "endeavouros": ("arch", "ID=endeavouros\nID_LIKE=arch\n"),
        "ubuntu": ("debian", "NAME=Ubuntu\nID=ubuntu\nID_LIKE=debian\n"),
        "fedora": ("fedora", "NAME=Fedora Linux\nID=fedora\n"),
        "opensuse-leap": (
            "opensuse",
            "NAME=openSUSE Leap\nID=opensuse-leap\nID_LIKE=\"suse opensuse\"\n",
        ),
        "unknown-id": ("unknown", "NAME=Mystery\nID=mysteryos\n"),
        "no-id": ("unknown", "NAME=Broken\n"),
        "missing-file": ("unknown", None),
    }

    def test_family_mapping_is_exact(self):
        for name, (expected, content) in self.CASES.items():
            with self.subTest(distro=name):
                with tempfile.TemporaryDirectory() as tmp:
                    env = {}
                    if content is None:
                        env["APPINSTALL_TEST_OS_RELEASE"] = str(
                            Path(tmp) / "does-not-exist"
                        )
                    else:
                        env["APPINSTALL_TEST_OS_RELEASE"] = write_os_release(
                            tmp, content
                        )
                    rc, out, err = run_sourced("detect_family", env_extra=env)
                    self.assertEqual((rc, out.strip()), (0, expected))

    def test_distro_id_is_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = {
                "APPINSTALL_TEST_OS_RELEASE": write_os_release(
                    tmp, "ID=cachyos\nID_LIKE=arch\n"
                )
            }
            rc, out, _ = run_sourced("detect_distro_id", env_extra=env)
            self.assertEqual((rc, out.strip()), (0, "cachyos"))


class ReleaseResolutionTests(unittest.TestCase):
    RELEASE_JSON = {
        "tag_name": "v1.0.0",
        "prerelease": False,
        "draft": False,
        "assets": [
            {"name": "abood-appinstall-1.0.0-1-any.pkg.tar.zst",
             "browser_download_url":
                 "https://github.com/aboodmohd/-AppInstall/releases/download/"
                 "v1.0.0/abood-appinstall-1.0.0-1-any.pkg.tar.zst"},
            {"name": "SHA256SUMS",
             "browser_download_url":
                 "https://github.com/aboodmohd/-AppInstall/releases/download/"
                 "v1.0.0/SHA256SUMS"},
            {"name": "RELEASE_VERIFICATION.txt",
             "browser_download_url":
                 "https://github.com/aboodmohd/-AppInstall/releases/download/"
                 "v1.0.0/RELEASE_VERIFICATION.txt"},
            {"name": "appinstall-release.json",
             "browser_download_url":
                 "https://github.com/aboodmohd/-AppInstall/releases/download/"
                 "v1.0.0/appinstall-release.json"},
            {"name": "appinstall-release.json.asc",
             "browser_download_url":
                 "https://github.com/aboodmohd/-AppInstall/releases/download/"
                 "v1.0.0/appinstall-release.json.asc"},
        ],
    }

    def resolve(self, obj_or_none, family="arch"):
        with tempfile.TemporaryDirectory() as tmp:
            if obj_or_none is None:
                env = {}
            else:
                path = Path(tmp) / "releases.json"
                path.write_text(json.dumps(obj_or_none))
                env = {"APPINSTALL_TEST_RELEASES_JSON": str(path)}
            rc, out, err = run_sourced(f"resolve_release {family}", env_extra=env)
            return rc, out.strip(), err.strip()

    def test_resolves_tag_and_asset_urls(self):
        rc, line, err = self.resolve(self.RELEASE_JSON)
        self.assertEqual(rc, 0)
        tag, pkg_url, sums_url, pkg_name, manifest_url, signature_url, _ = line.split("|")
        self.assertEqual(tag, "v1.0.0")
        self.assertEqual(pkg_name, "abood-appinstall-1.0.0-1-any.pkg.tar.zst")
        self.assertTrue(pkg_url.endswith("abood-appinstall-1.0.0-1-any.pkg.tar.zst"))
        self.assertTrue(sums_url.endswith("SHA256SUMS"))
        self.assertTrue(manifest_url.endswith("appinstall-release.json"))
        self.assertTrue(signature_url.endswith("appinstall-release.json.asc"))

    def test_selects_only_native_package_from_mixed_release(self):
        data = json.loads(json.dumps(self.RELEASE_JSON))
        name = "abood-appinstall_1.0.0-1_all.deb"
        data["assets"].append({
            "name": name,
            "browser_download_url":
                "https://github.com/aboodmohd/-AppInstall/releases/download/v1.0.0/" + name,
        })
        for family, expected in (("arch", data["assets"][0]["name"]), ("debian", name)):
            with self.subTest(family=family):
                rc, line, err = self.resolve(data, family)
                self.assertEqual(rc, 0, err)
                self.assertEqual(line.split("|")[3], expected)

    def test_fedora_selects_only_rpm_from_mixed_release(self):
        data = json.loads(json.dumps(self.RELEASE_JSON))
        for name in ("abood-appinstall_1.0.0-1_all.deb",
                     "abood-appinstall-1.0.0-1.noarch.rpm"):
            data["assets"].append({
                "name": name,
                "browser_download_url":
                    "https://github.com/aboodmohd/-AppInstall/releases/download/v1.0.0/" + name,
            })
        rc, line, err = self.resolve(data, "fedora")
        self.assertEqual(rc, 0, err)
        self.assertEqual(line.split("|")[3], "abood-appinstall-1.0.0-1.noarch.rpm")

    def test_fedora_refuses_release_without_native_rpm(self):
        rc, line, _ = self.resolve(self.RELEASE_JSON, "fedora")
        self.assertEqual((rc, line), (4, ""))

    def test_fedora_rejects_mismatched_tag_untrusted_url_and_duplicate(self):
        for mutation in ("tag", "url", "duplicate"):
            with self.subTest(mutation=mutation):
                data = json.loads(json.dumps(self.RELEASE_JSON))
                name = "abood-appinstall-1.0.0-1.noarch.rpm"
                url = "https://github.com/aboodmohd/-AppInstall/releases/download/v1.0.0/" + name
                data["assets"].append({"name": name, "browser_download_url": url})
                if mutation == "tag":
                    data["assets"][-1]["name"] = "abood-appinstall-1.1.0-1.noarch.rpm"
                    data["assets"][-1]["browser_download_url"] = url.replace(name, "abood-appinstall-1.1.0-1.noarch.rpm")
                elif mutation == "url":
                    data["assets"][-1]["browser_download_url"] = "https://example.org/" + name
                else:
                    data["assets"].append(data["assets"][-1])
                rc, _, _ = self.resolve(data, "fedora")
                self.assertEqual(rc, 4)

    def test_fedora_dnf_install_with_consent(self):
        with tempfile.TemporaryDirectory() as tmp:
            binary = Path(tmp) / "appinstall"
            binary.touch()
            rc, out, err = run_sourced(
                'APP_BIN="$TEST_BIN"; ASSUME_YES=1; '
                'run_root() { printf "%s\\n" "$@"; }; '
                'install_package_file /tmp/abood-appinstall-1.0.0-1.noarch.rpm fedora',
                env_extra={"TEST_BIN": str(binary)},
            )
            self.assertEqual(rc, 0, err)
            self.assertEqual(out.splitlines()[-4:], [
                "dnf", "-y", "install", "/tmp/abood-appinstall-1.0.0-1.noarch.rpm",
            ])

    def test_apt_fails_when_release_only_has_arch_package(self):
        rc, line, _ = self.resolve(self.RELEASE_JSON, "debian")
        self.assertEqual((rc, line), (4, ""))

    def test_apt_installs_only_required_dependencies(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "appinstall"
            path.touch()
            rc, out, err = run_sourced(
                'APP_BIN="$TEST_BIN"; ASSUME_YES=1; '
                'run_root() { printf "%s\\n" "$@"; }; '
                'install_package_file /tmp/abood-appinstall_1.0.0-1_all.deb debian',
                env_extra={"TEST_BIN": str(path)},
            )
            self.assertEqual(rc, 0, err)
            self.assertEqual(out.splitlines()[-5:], [
                "apt-get", "--no-install-recommends", "-y", "install",
                "/tmp/abood-appinstall_1.0.0-1_all.deb",
            ])

    def test_signature_assets_are_not_picked_as_package(self):
        data = json.loads(json.dumps(self.RELEASE_JSON))
        data["assets"][0]["browser_download_url"] += ".sig"
        data["assets"].append(
            {"name": "abood-appinstall-1.0.0-1-any.pkg.tar.zst.sig",
             "browser_download_url":
                 "https://x/y/abood-appinstall-1.0.0-1-any.pkg.tar.zst.sig"})
        rc, line, _ = self.resolve(data)
        self.assertNotEqual(rc, 0, "a .sig file must never satisfy the package slot")

    def test_missing_sums_asset_fails(self):
        data = json.loads(json.dumps(self.RELEASE_JSON))
        data["assets"] = data["assets"][:1]
        rc, _, _ = self.resolve(data)
        self.assertNotEqual(rc, 0)

    def test_no_release_at_all_fails(self):
        data = {"message": "Not Found"}
        rc, _, _ = self.resolve(data)
        self.assertNotEqual(rc, 0)

    def test_rejects_unstable_or_untrusted_assets(self):
        import copy
        for mutation in ("draft", "prerelease", "url", "duplicate", "tag"):
            data = copy.deepcopy(self.RELEASE_JSON)
            if mutation in ("draft", "prerelease"):
                data[mutation] = True
            elif mutation == "url":
                data["assets"][0]["browser_download_url"] = "https://example.com/package"
            elif mutation == "duplicate":
                data["assets"].append(data["assets"][0])
            else:
                data["tag_name"] = "v1|injected"
            with self.subTest(mutation=mutation):
                rc, _, _ = self.resolve(data)
                self.assertEqual(rc, 4)



class ChecksumVerificationTests(unittest.TestCase):
    PKG_NAME = "abood-appinstall-1.0.0-1-any.pkg.tar.zst"

    def make_dir(self, raw=b"payload-bytes"):
        tmp = tempfile.mkdtemp(prefix="appinstall-checksum-")
        pkg = Path(tmp) / self.PKG_NAME
        pkg.write_bytes(raw)
        return tmp, raw

    def sums_line(self, raw):
        import hashlib
        return f"{hashlib.sha256(raw).hexdigest()}  {self.PKG_NAME}\n"

    def test_matching_checksum_passes(self):
        tmp, raw = self.make_dir()
        (Path(tmp) / "SHA256SUMS").write_text(self.sums_line(raw))
        rc, out, err = run_sourced(f"verify_checksums '{tmp}' '{self.PKG_NAME}'")
        self.assertEqual(rc, 0)

    def test_tampered_package_fails(self):
        tmp, raw = self.make_dir()
        (Path(tmp) / "SHA256SUMS").write_text(self.sums_line(raw))
        (Path(tmp) / self.PKG_NAME).write_bytes(raw + b"tampered")
        rc, out, err = run_sourced(f"verify_checksums '{tmp}' '{self.PKG_NAME}'")
        self.assertEqual(rc, 3)

    def test_missing_manifest_line_fails(self):
        tmp, raw = self.make_dir()
        (Path(tmp) / "SHA256SUMS").write_text(
            f"{self.sums_line(raw)} references-none  no-such-file\n"
        )
        # Manifest contains no line for the package at all.
        (Path(tmp) / "SHA256SUMS").write_text(
            "aa  some-unrelated-file\n"
        )
        rc, _, _ = run_sourced(f"verify_checksums '{tmp}' '{self.PKG_NAME}'")
        self.assertEqual(rc, 3)

    def test_duplicated_manifest_lines_fail(self):
        tmp, raw = self.make_dir()
        (Path(tmp) / "SHA256SUMS").write_text(self.sums_line(raw) * 2)
        rc, _, _ = run_sourced(f"verify_checksums '{tmp}' '{self.PKG_NAME}'")
        self.assertEqual(rc, 3)

    def test_manifest_with_other_release_assets_passes(self):
        tmp, raw = self.make_dir()
        (Path(tmp) / "SHA256SUMS").write_text(
            self.sums_line(raw) + "0" * 64 + "  unavailable-source.tar.gz\n")
        rc, _, _ = run_sourced(f"verify_checksums '{tmp}' '{self.PKG_NAME}'")
        self.assertEqual(rc, 0)



class PackageVersionTests(unittest.TestCase):
    def test_version_extraction(self):
        cases = {
            "abood-appinstall-1.0.0-1-any.pkg.tar.zst": "1.0.0-1",
            "abood-appinstall-1.2.3-1-any.pkg.tar.zst": "1.2.3-1",
            "abood-appinstall-1.0.0b1-1-any.pkg.tar.zst": "1.0.0b1-1",
        }
        for name, expected in cases.items():
            with self.subTest(name=name):
                rc, out, _ = run_sourced(f"package_version_from_asset '{name}'")
                self.assertEqual((rc, out.strip()), (0, expected))


class FedoraVersionTests(unittest.TestCase):
    def test_rpm_basename_yields_version(self):
        rc, out, err = run_sourced(
            "package_version_from_asset 'abood-appinstall-1.5.0-1.noarch.rpm'")
        self.assertEqual((rc, out.strip()), (0, "1.5.0-1"), err)

    def test_rpm_native_compare(self):
        for outcome, expected in (("-1", "lt"), ("0", "eq"), ("1", "gt")):
            with self.subTest(result=outcome):
                rc, out, err = run_sourced(
                    f'rpm() {{ test "$1" = --eval; printf "%s\\n" {outcome}; }}; '
                    'version_relation 1.5.0-1 1.6.0-1 fedora')
                self.assertEqual((rc, out.strip()), (0, expected), err)

    def test_rpm_comparison_rejects_unsafe_metadata(self):
        rc, out, err = run_sourced(
            "version_relation \"1.0.0'evil\" 1.1.0-1 fedora")
        self.assertEqual((rc, out.strip()), (0, "unk"), err)

    def test_only_fedora_44_passes_version_gate(self):
        for version in ("43", "45", "999"):
            with self.subTest(version=version):
                with tempfile.TemporaryDirectory() as tmp:
                    config = write_os_release(
                        tmp, f"ID=fedora\nVERSION_ID={version}\n")
                    rc, out, err = run_sourced(
                        "main", env_extra={"APPINSTALL_TEST_OS_RELEASE": config})
                    self.assertEqual(rc, 2, (out, err))
                    self.assertIn("Only Fedora 44", err)


class MimeStateTests(unittest.TestCase):
    """Per-user MIME default management: backup → set → restore round trip,
    with a mimeapps.list-file-driven xdg-mime shim (mirrors real xdg-mime
    semantics: defaults live in $XDG_CONFIG_HOME/mimeapps.list under
    [Default Applications]) so the real desktop configuration is never touched."""

    def setUp(self):
        self.home = Path(tempfile.mkdtemp(prefix="appinstall-mime-"))
        self.bin = self.home / "bin"
        self.bin.mkdir()
        self.config = self.home / ".config"
        self.mimeapps = self.config / "mimeapps.list"
        self.shim = self.bin / "xdg-mime"
        self.shim.write_text(self.SHIM_BODY)
        self.shim.chmod(0o755)

    SHIM_BODY = r"""#!/usr/bin/env python3
import os
import sys

mimeapps = os.path.join(
    os.environ.get("XDG_CONFIG_HOME",
                   os.path.join(os.environ["HOME"], ".config")),
    "mimeapps.list")

args = sys.argv[1:]


def query_default(mime):
    if not os.path.exists(mimeapps):
        print("")
        return
    insec = False
    for line in open(mimeapps, encoding="utf-8"):
        s = line.strip()
        if s.startswith("[") and s.endswith("]"):
            insec = s == "[Default Applications]"
            continue
        if insec and "=" in s:
            key, val = s.split("=", 1)
            if key.strip() == mime:
                print(val.strip().rstrip(";").strip())
                return
    print("")


def set_default(handler, mimes):
    os.makedirs(os.path.dirname(mimeapps), exist_ok=True)
    data = ""
    if os.path.exists(mimeapps):
        data = open(mimeapps, encoding="utf-8").read()
    out_lines = []
    insec = False
    remaining = list(mimes)
    saw_default = False
    for orig in data.splitlines():
        s = orig.strip()
        if s.startswith("[") and s.endswith("]"):
            if saw_default:
                # leaving the Default section: flush any inserts here
                for m in remaining:
                    out_lines.append(f"{m}={handler}")
                remaining = []
            insec = s == "[Default Applications]"
            if insec:
                saw_default = True
            out_lines.append(orig)
            continue
        if insec and "=" in s:
            key = s.split("=", 1)[0].strip()
            if key in mimes:
                out_lines.append(f"{key}={handler}")
                remaining.remove(key)
                continue
        out_lines.append(orig)
    if not saw_default:
        out_lines.append("[Default Applications]")
    for m in remaining:
        out_lines.append(f"{m}={handler}")
    open(mimeapps, "w", encoding="utf-8").write("\n".join(out_lines) + "\n")


if not args:
    sys.exit(1)
if args[0] == "query":
    query_default(args[2] if args[1] == "default" else args[1])
elif args[0] == "default":
    mimes = args[2:]
    if not mimes:
        sys.exit(1)
    set_default(args[1], mimes)
else:
    sys.exit(1)
"""

    def env_for(self):
        return {
            "XDG_CONFIG_HOME": str(self.config),
            "HOME": str(self.home),
        }

    def query(self, mime):
        """Query through the shim (mirrors xdg-mime query default semantics)."""
        env = self.env_for()
        env["PATH"] = str(self.bin) + os.pathsep + os.environ["PATH"]
        proc = subprocess.run(
            [str(self.bin / "xdg-mime"), "query", "default", mime],
            capture_output=True, text=True, env=env,
        )
        return proc.stdout.strip()

    def seed_previous_defaults(self, mapping):
        """Write a starting mimeapps.list exactly as the desktop would leave it."""
        self.config.mkdir(parents=True, exist_ok=True)
        lines = ["[Default Applications]"]
        for mime, handler in mapping.items():
            if handler is not None:
                lines.append(f"{mime}={handler}")
        self.mimeapps.write_text("\n".join(lines) + "\n")

    def run_snippet(self, snippet):
        return run_sourced(
            snippet, env_extra=self.env_for(), home=str(self.home),
            path_prepend=self.bin,
        )

    def read_backup_tsv(self):
        path = self.home / ".local" / "share" / "appinstall" / "installer" / \
            "previous-mime-defaults.tsv"
        self.assertTrue(path.is_file(), f"backup TSV missing: {path}")
        rows = {}
        for line in path.read_text().splitlines():
            if "\t" in line:
                mime, val = line.split("\t", 1)
                rows[mime] = val
        return rows

    def test_backup_set_restore_roundtrip(self):
        previous = {
            "application/x-deb": "other-deb-handler.desktop",
            "application/vnd.appimage": None,
        }
        self.seed_previous_defaults(previous)

        # 1) backup + set defaults + drop console noise
        snippet = (
            "backup_mime_defaults >/dev/null; "
            "write_restore_script; "
            "set_mime_defaults >/dev/null 2>&1"
        )
        rc, _, err = self.run_snippet(snippet)
        self.assertEqual(rc, 0, f"set_mime_defaults failed: {err}")

        # 2) every advertised MIME now points at AppInstall per-user
        for mime in ALL_MIMES:
            self.assertEqual(self.query(mime), "io.github.aboodmohd.AppInstall.desktop", mime)

        # 3) backup preserved the previous state exactly,
        #    including the *unset* entry
        saved = self.read_backup_tsv()
        self.assertIn("application/x-deb", saved)
        self.assertEqual(saved["application/x-deb"], "other-deb-handler.desktop")
        self.assertIn("application/vnd.appimage", saved)
        self.assertEqual(saved["application/vnd.appimage"], "")

        # 4) restore script exists at the documented path
        restore = self.home / ".local" / "share" / "appinstall" / "installer" / \
            "restore-mime-defaults.sh"
        self.assertTrue(restore.is_file())
        self.assertTrue(os.access(restore, os.X_OK))

        # 5) run the restore script in a fresh shell (same fake env)
        env = self.env_for()
        env["PATH"] = str(self.bin) + os.pathsep + os.environ["PATH"]
        env["HOME"] = str(self.home)
        proc = subprocess.run([str(restore)], capture_output=True, text=True, env=env)
        self.assertEqual(proc.returncode, 0, proc.stderr)

        # 6) previous state fully restored: known handler back, unset stays unset
        self.assertEqual(
            self.query("application/x-deb"), "other-deb-handler.desktop"
        )
        self.assertEqual(self.query("application/vnd.appimage"), "")
        for mime in ALL_MIMES:
            if mime in previous and previous[mime] is None:
                self.assertEqual(self.query(mime), "", mime)

    def test_backup_is_idempotent(self):
        # First backup wins; running the flow twice must not overwrite it.
        self.seed_previous_defaults({"application/x-rpm": "first-owner.desktop"})
        rc1, _, _ = self.run_snippet("backup_mime_defaults >/dev/null")
        self.assertEqual(rc1, 0)
        saved1 = self.read_backup_tsv()
        self.assertEqual(saved1["application/x-rpm"], "first-owner.desktop")

        # Simulate later defaults changing (as after set_mime_defaults):
        rc2, _, _ = self.run_snippet("backup_mime_defaults >/dev/null")
        self.assertEqual(rc2, 0)
        saved2 = self.read_backup_tsv()
        self.assertEqual(saved1, saved2, "second run must keep the FIRST backup")

    def test_restore_preserves_user_changes_after_installation(self):
        """After AppInstall sets defaults, if the user changes one MIME away
        from AppInstall, restore must keep that user change and only revert
        MIMEs where AppInstall is still the default."""
        previous = {
            "application/x-deb": "other-deb-handler.desktop",
            "application/vnd.appimage": None,
        }
        self.seed_previous_defaults(previous)

        snippet = (
            "backup_mime_defaults >/dev/null; "
            "write_restore_script; "
            "set_mime_defaults >/dev/null 2>&1"
        )
        rc, _, err = self.run_snippet(snippet)
        self.assertEqual(rc, 0, f"set_mime_defaults failed: {err}")
        for mime in ALL_MIMES:
            self.assertEqual(self.query(mime), "io.github.aboodmohd.AppInstall.desktop", mime)

        # User changes one MIME away from AppInstall AFTER installation.
        env = self.env_for()
        env["PATH"] = str(self.bin) + os.pathsep + os.environ["PATH"]
        env["HOME"] = str(self.home)
        subprocess.run(
            [str(self.bin / "xdg-mime"), "default", "user-picked.desktop",
             "application/vnd.appimage"],
            capture_output=True, text=True, env=env,
        )
        self.assertEqual(
            self.query("application/vnd.appimage"), "user-picked.desktop"
        )

        # Restore: deb reverts to previous handler; appimage keeps user's pick.
        restore = self.home / ".local" / "share" / "appinstall" / "installer" / \
            "restore-mime-defaults.sh"
        proc = subprocess.run([str(restore)], capture_output=True, text=True, env=env)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(
            self.query("application/x-deb"), "other-deb-handler.desktop"
        )
        self.assertEqual(
            self.query("application/vnd.appimage"), "user-picked.desktop",
            "user-made change after installation must be preserved"
        )

    def test_restore_preserves_changed_handler_with_previous_default(self):
        self.seed_previous_defaults({"application/x-deb": "old.desktop"})
        rc, _, err = self.run_snippet(
            'backup_mime_defaults >/dev/null; write_restore_script; '
            'set_mime_defaults >/dev/null; '
            'xdg-mime default new.desktop application/x-deb; '
            '"$STATE_RESTORE_SCRIPT"')
        self.assertEqual(rc, 0, err)
        self.assertEqual(self.query("application/x-deb"), "new.desktop")

    def test_yes_does_not_set_defaults(self):
        self.seed_previous_defaults({"application/x-deb": "old.desktop"})
        rc, _, err = self.run_snippet(
            'detect_family() { echo arch; }; ASSUME_YES=1; maybe_set_defaults')
        self.assertEqual(rc, 0, err)
        self.assertEqual(self.query("application/x-deb"), "old.desktop")
        self.assertFalse((self.home / ".local/share/appinstall/installer").exists())

    def test_dry_run_with_explicit_flags_has_no_side_effects(self):
        self.seed_previous_defaults({"application/x-deb": "old.desktop"})
        original = self.mimeapps.read_bytes()
        rc, _, err = self.run_snippet(
            'DRY_RUN=1; SET_DEFAULTS=1; WITH_OPTIONAL=1; '
            'run_root() { exit 99; }; podman() { exit 98; }; '
            'maybe_set_defaults; audit_optional_backends; rootless_podman_report; '
            'uninstall_flow')
        self.assertEqual(rc, 0, err)
        self.assertEqual(self.mimeapps.read_bytes(), original)
        self.assertFalse((self.home / ".local/share/appinstall/installer").exists())

    def test_restore_removes_added_associations_and_keeps_other_sections(self):
        self.seed_previous_defaults({"application/x-deb": "old.desktop"})
        rc, _, err = self.run_snippet(
            'backup_mime_defaults >/dev/null; write_restore_script; '
            'set_mime_defaults >/dev/null')
        self.assertEqual(rc, 0, err)
        with self.mimeapps.open("a") as stream:
            stream.write("[Added Associations]\napplication/x-deb=io.github.aboodmohd.AppInstall.desktop;other.desktop;\n"
                         "[Removed Associations]\napplication/x-deb=blocked.desktop;\n")
        rc, _, err = self.run_snippet('"$STATE_RESTORE_SCRIPT"')
        self.assertEqual(rc, 0, err)
        self.assertEqual(self.query("application/x-deb"), "old.desktop")
        text = self.mimeapps.read_text()
        self.assertIn("application/x-deb=other.desktop;", text)
        self.assertIn("application/x-deb=blocked.desktop;", text)
        self.assertNotIn("io.github.aboodmohd.AppInstall.desktop", text)



class ShadowConflictTests(unittest.TestCase):
    """check_shadow_conflicts must never let --yes alone authorize removal
    of an existing user-local (source) installation."""

    def setup_shadow(self, home):
        bindir = Path(home) / ".local" / "bin"
        bindir.mkdir(parents=True, exist_ok=True)
        (bindir / "abood-appinstall").write_text("#!/bin/sh\necho source-install\n")
        (bindir / "abood-appinstall").chmod(0o755)

    def run_conflict(self, env_extra):
        home = tempfile.mkdtemp(prefix="appinstall-conflict-")
        self.setup_shadow(home)
        env = {
            "HOME": str(home),
            "XDG_DATA_HOME": str(Path(home) / ".local" / "share"),
            "XDG_CONFIG_HOME": str(Path(home) / ".config"),
        }
        env.update(env_extra)
        return run_sourced("check_shadow_conflicts", env_extra=env, home=home)

    def test_yes_alone_does_not_authorize_removal(self):
        rc, _, _ = self.run_conflict({"ASSUME_YES": "1", "DRY_RUN": "0"})
        self.assertEqual(rc, 2, "--yes must not remove a source install without --remove-source-install")

    def test_remove_source_install_refuses_unverified_file(self):
        home = tempfile.mkdtemp(prefix="appinstall-remove-")
        self.setup_shadow(home)
        env = {
            "HOME": str(home),
            "XDG_DATA_HOME": str(Path(home) / ".local" / "share"),
            "XDG_CONFIG_HOME": str(Path(home) / ".config"),
            "REMOVE_SOURCE_INSTALL": "1",
            "DRY_RUN": "0",
        }
        rc, _, err = run_sourced("check_shadow_conflicts", env_extra=env, home=home)
        self.assertEqual(rc, 2, err)
        self.assertTrue((Path(home) / ".local/bin/abood-appinstall").exists())


class InstallerConsentTests(unittest.TestCase):
    def test_yes_requires_live_source_removal_confirmation(self):
        with tempfile.TemporaryDirectory() as home:
            ShadowConflictTests().setup_shadow(home)
            rc, _, _ = run_sourced(
                'ASSUME_YES=1; TTY_OK=1; tty_read_line() { echo n; }; '
                'check_shadow_conflicts', home=home)
            self.assertEqual(rc, 2)
            self.assertTrue((Path(home) / '.local/bin/abood-appinstall').exists())

    def test_api_token_header_accepts_punctuation_without_argv_exposure(self):
        rc, out, err = run_sourced(
            'GITHUB_TOKEN="test.token-with+punctuation="; '
            'curl() { printf "ARG:%s\\n" "$@"; cat; }; api_get /example')
        self.assertEqual(rc, 0, err)
        self.assertIn('Authorization: Bearer test.token-with+punctuation=', out)
        self.assertNotIn('ARG:Authorization:', out)
        self.assertIn('ARG:@-', out)

    def test_api_rejects_header_injection(self):
        rc, _, _ = run_sourced("GITHUB_TOKEN=$'token\\r\\nInjected: header'; api_get /example")
        self.assertEqual(rc, 4)

    def test_optional_packages_are_explicit_and_noninteractive_with_yes(self):
        rc, out, err = run_sourced(
            'ASSUME_YES=1; WITH_OPTIONAL=1; '
            'missing_optional_pkgs() { printf "flatpak\\npodman\\n"; }; '
            'run_root() { printf "ARG:%s\\n" "$@"; }; '
            'audit_optional_backends')
        self.assertEqual(rc, 0, err)
        self.assertIn('ARG:--noconfirm', out)
        self.assertIn('ARG:flatpak', out)
        self.assertIn('ARG:podman', out)
        self.assertNotIn('ARG:--asdeps', out)



class PipedEntrypointTests(unittest.TestCase):
    """The advertised curl | bash invocation must not crash under set -u."""

    def test_bash_stdin_executes_entrypoint_without_unbound_bash_source(self):
        # bash -s reads install.sh from stdin, just like curl ... | bash.
        # --help and --version are network-free and must execute the entrypoint.
        for flag, expected in (
            ("--help", "AppInstall one-command installer"),
            ("--version", "appinstall-installer"),
        ):
            with self.subTest(flag=flag), tempfile.TemporaryDirectory() as home:
                env = os.environ.copy()
                env["HOME"] = home
                env["XDG_DATA_HOME"] = str(Path(home) / ".local/share")
                env["XDG_CONFIG_HOME"] = str(Path(home) / ".config")
                proc = subprocess.run(
                    ["bash", "-s", "--", flag],
                    input=SCRIPT.read_text(encoding="utf-8"),
                    capture_output=True,
                    text=True,
                    env=env,
                    timeout=15,
                )
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertIn(expected, proc.stdout)
                self.assertNotIn("unbound variable", proc.stderr)



class UninstallHintTests(unittest.TestCase):
    def test_uninstall_hint_is_a_valid_curl_to_bash_command(self):
        # The installer runs with $0 == "bash" when piped via curl; an
        # instruction saying "bash --uninstall" would be incorrect.
        source = SCRIPT.read_text(encoding="utf-8")
        lines = [
            line.strip() for line in source.splitlines()
            if 'info "To remove AppInstall entirely' in line
        ]
        self.assertEqual(len(lines), 1)
        self.assertIn(
            "curl -fsSL https://raw.githubusercontent.com/"
            "aboodmohd/-AppInstall/main/install.sh"
            " | bash -s -- --uninstall",
            lines[0],
        )
        self.assertNotIn("$0 --uninstall", lines[0])


class NativeReanchorTrustTests(unittest.TestCase):
    """U-F1 native side: --reanchor-trust re-verifies the installed version's
    official signed release and advances the floor without installing."""

    RELEASE = {
        "tag_name": "v2.0.1", "draft": False, "prerelease": False,
        "assets": [
            {"name": "abood-appinstall-2.0.1-1-any.pkg.tar.zst", "size": 10,
             "browser_download_url": "https://github.com/aboodmohd/-AppInstall/releases/download/v2.0.1/abood-appinstall-2.0.1-1-any.pkg.tar.zst"},
            {"name": "SHA256SUMS", "size": 10,
             "browser_download_url": "https://github.com/aboodmohd/-AppInstall/releases/download/v2.0.1/SHA256SUMS"},
            {"name": "appinstall-release.json", "size": 10,
             "browser_download_url": "https://github.com/aboodmohd/-AppInstall/releases/download/v2.0.1/appinstall-release.json"},
            {"name": "appinstall-release.json.asc", "size": 10,
             "browser_download_url": "https://github.com/aboodmohd/-AppInstall/releases/download/v2.0.1/appinstall-release.json.asc"},
        ],
    }

    def resolve_tag(self, tag, family="arch"):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "release.json"
            path.write_text(json.dumps(self.RELEASE))
            rc, out, err = run_sourced(
                f'api_get() {{ cat "{path}"; }}; resolve_release_for_tag {family} {tag}',
                env_extra={})
            return rc, out.strip(), err.strip()

    def test_resolve_release_for_tag_rejects_malformed_tag(self):
        for tag in ("v1.0", "2.0.1", "v1.0.0rc1", "", "vx.y.z"):
            with self.subTest(tag=tag):
                rc, _, err = self.resolve_tag(tag)
                self.assertEqual(rc, 2, err)

    def test_resolve_release_for_tag_enforces_tag_match(self):
        rc, line, err = self.resolve_tag("v2.0.1")
        self.assertEqual(rc, 0, err)
        self.assertEqual(line.split("|")[0], "v2.0.1")
        # A different requested tag must be refused even though the release
        # document is otherwise valid.
        rc, _, err = self.resolve_tag("v9.9.9")
        self.assertNotEqual(rc, 0)

    def test_reanchor_refuses_without_installed_package(self):
        rc, _, err = run_sourced('reanchor_native_trust arch ""')
        self.assertEqual(rc, 2)
        self.assertIn("No installed native AppInstall package", err)

    def test_reanchor_dry_run_changes_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "release.json"
            path.write_text(json.dumps(self.RELEASE))
            rc, out, err = run_sourced(f"""
                api_get() {{ cat "{path}"; }}
                download_to() {{ echo DOWNLOAD >&2; return 0; }}
                DRY_RUN=1 reanchor_native_trust arch 2.0.1-1
            """)
            self.assertEqual(rc, 0, err)
            self.assertIn("[dry-run]", out)
            self.assertIn("advance the trust floor", out)
            self.assertNotIn("DOWNLOAD", err)

    def test_reanchor_advances_floor_and_installs_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "release.json"
            path.write_text(json.dumps(self.RELEASE))
            rc, out, err = run_sourced(f"""
                api_get() {{ cat "{path}"; }}
                download_to() {{ return 0; }}
                verify_signed_release() {{ VERIFY=1; return 0; }}
                verify_checksums() {{ return 0; }}
                verify_native_payload() {{ return 0; }}
                installed_version() {{ printf '2.0.1-1\\n'; }}
                advance_signed_release() {{ ADVANCE=1; return 0; }}
                install_package_file() {{ echo INSTALL_CALLED >&2; return 1; }}
                stage_native_evidence() {{ echo STAGE_CALLED >&2; return 1; }}
                reanchor_native_trust arch 2.0.1-1
                printf 'VERIFY=%s ADVANCE=%s\\n' "$VERIFY" "$ADVANCE"
            """)
            self.assertEqual(rc, 0, err)
            self.assertIn("VERIFY=1 ADVANCE=1", out)
            self.assertNotIn("INSTALL_CALLED", err)
            self.assertNotIn("STAGE_CALLED", err)
            self.assertIn("re-anchored", out)

    def test_reanchor_refuses_payload_mismatch(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "release.json"
            path.write_text(json.dumps(self.RELEASE))
            rc, out, err = run_sourced(f"""
                api_get() {{ cat "{path}"; }}
                download_to() {{ return 0; }}
                verify_signed_release() {{ return 0; }}
                verify_checksums() {{ return 0; }}
                verify_native_payload() {{ return 1; }}
                installed_version() {{ printf '2.0.1-1\\n'; }}
                advance_signed_release() {{ echo ADVANCE_CALLED >&2; return 0; }}
                reanchor_native_trust arch 2.0.1-1
            """)
            self.assertNotEqual(rc, 0)
            self.assertIn("payload does not match", err)
            self.assertNotIn("ADVANCE_CALLED", err)


if __name__ == "__main__":
    unittest.main()
