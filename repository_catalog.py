"""Read-only searches of AppInstall-owned Debian/Fedora repository indexes.

Package records come from APT/DNF within the user's rootless Distrobox
containers, never from guessed download URLs or a hand-written app list.
No container is created merely by browsing. First-time preparation requires
an explicit confirmation in the UI, and all install operations have their
own transaction-review step in container_ui.Workflow.
"""
from concurrent.futures import as_completed
from functools import lru_cache
from html.parser import HTMLParser
import json
import os
import platform
import re
import shutil
import signal
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from lazy_imports import lazy as _lazy

backend = _lazy('container_backend', globals(), alias='backend')

SEARCH_LIMIT = 240
PACKAGE_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9+_.-]{0,127}\Z")
SEARCH_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9 _+.-]{1,79}\Z")


class CatalogNotReady(RuntimeError):
    """The user has not prepared this AppInstall-managed package repository."""


class RepositoryQueryCancelled(RuntimeError):
    """An in-flight repository query was aborted by cancellation."""


def kind_for(source):
    try:
        return {"DEB": "deb", "RPM": "rpm"}[source]
    except KeyError as error:
        raise ValueError("Unknown repository format.") from error


def validate_name(name):
    if not isinstance(name, str) or not PACKAGE_RE.fullmatch(name):
        raise ValueError("Invalid repository package name.")
    return name


def _identity(kind):
    if kind not in backend.SPECS:
        raise ValueError("Unsupported repository format.")
    container, image = backend.SPECS[kind]
    return {"kind": kind, "container": container, "image": image}


def ready(kind):
    """Only query a previously owned container; never create or pull it."""
    info = _identity(kind)
    ownership = backend.state_dir() / (info["container"] + ".json")
    if not ownership.is_file() or not shutil.which("podman") or not shutil.which("distrobox"):
        return False
    try:
        if json.loads(ownership.read_text()).get("image") != info["image"]:
            return False
        result = subprocess.run(["podman", "container", "exists", info["container"]],
                                env=backend.ENV, stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL, timeout=10)
        return result.returncode == 0
    except (OSError, ValueError, subprocess.SubprocessError):
        return False


_QUERY_POLL_INTERVAL = 0.05


def _kill_tree(process):
    """Kill the new-session query child and every descendant in its group."""
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except OSError:
        pass
    try:
        process.kill()
    except OSError:
        pass


def _run(kind, args, timeout=65, cancelled=None):
    info = _identity(kind)
    if not ready(kind):
        raise CatalogNotReady(
            "Prepare the " + ("Debian" if kind == "deb" else "Fedora")
            + " repository to enable searchable results.")
    argv = ["distrobox", "enter", "--name", info["container"],
            "--no-tty", "--", *args]
    try:
        process = subprocess.Popen(argv, env=backend.ENV, stdout=subprocess.PIPE,
                                   stderr=subprocess.PIPE, text=True,
                                   errors="replace", start_new_session=True)
    except OSError as error:
        raise RuntimeError("Repository query failed: " + str(error)) from error
    # communicate() drains both pipes (a catalog query can exceed the pipe
    # buffer, so a manual read loop could deadlock) and waits for the child.
    # It cannot be interrupted mid-call, so a watchdog polls ``cancelled`` and
    # the deadline and kills the child, which unwinds communicate(). This makes
    # a query abortable on shutdown / superseding search instead of blocking
    # uninterruptibly until its timeout (the GUI-F15 / catalog-shutdown fix).
    stop = threading.Event()
    outcome = []

    def _watch():
        deadline = time.monotonic() + timeout
        while not stop.wait(_QUERY_POLL_INTERVAL):
            if cancelled is not None and cancelled():
                outcome.append("cancelled")
                break
            if time.monotonic() >= deadline:
                outcome.append("timeout")
                break
        if outcome:
            # Kill the whole group even when the session leader has already
            # exited: a background descendant may still hold the output pipe
            # open, and only a group kill releases it.
            _kill_tree(process)

    watcher = threading.Thread(target=_watch, daemon=True)
    watcher.start()
    try:
        stdout, stderr = process.communicate()
    finally:
        stop.set()
    if outcome and outcome[0] == "cancelled":
        raise RepositoryQueryCancelled("Repository query cancelled.")
    if outcome and outcome[0] == "timeout":
        raise RuntimeError("Repository query failed: the query exceeded its "
                           + str(timeout) + " second time limit.")
    if process.returncode:
        raise RuntimeError("Repository query failed: "
                           + ((stdout or "") + (stderr or ""))[-2000:])
    if len(stdout or "") > 4 * 1024 * 1024:
        raise RuntimeError("Repository returned too much metadata.")
    return stdout


def prepare(kind, cancelled=None):
    """Explicitly authorized setup; package index refresh runs in a worker.

    ``cancelled`` (optional predicate) lets a shutdown or superseding request
    kill the in-flight refresh instead of waiting out the command timeout."""
    info = _identity(kind)
    engine = backend.Engine()
    extra = {} if cancelled is None else {"cancelled": cancelled}
    try:
        engine.ensure(info, **extra)  # Rootless ownership and repository validation.
        if kind == "deb":
            engine.enter(info, ["sudo", "apt-get", "update"], **extra)
        else:
            engine.enter(info, ["sudo", "dnf", "makecache", "--refresh"], **extra)
    finally:
        engine.close()
    if not ready(kind):
        raise RuntimeError("Container setup did not complete.")


def _rows(kind, content, limit=SEARCH_LIMIT):
    """Normalize package manager output; never interpret text as shell input."""
    results, seen = [], set()
    for line in content.splitlines():
        if kind == "deb":
            if " - " not in line:
                continue
            name, summary = line.split(" - ", 1)
            version, arch = "", ""
        else:
            cols = line.split("\t")
            if len(cols) != 4:
                continue
            name, summary, version, arch = cols
            if arch not in ("x86_64", "aarch64", "noarch"):
                continue
        if not PACKAGE_RE.fullmatch(name) or name in seen:
            continue
        seen.add(name)
        source = "DEB" if kind == "deb" else "RPM"
        results.append({
            "appId": name, "name": name,
            "summary": " ".join(summary.split())[:300],
            "iconUrl": "", "category": "Debian 13" if kind == "deb" else "Fedora 44",
            "source": source, "installUrl": "", "version": version,
            "sourceUrl": ("https://packages.debian.org/trixie/" + urllib.parse.quote(name)
                          if kind == "deb" else
                          "https://packages.fedoraproject.org/pkgs/" + urllib.parse.quote(name) + "/"),
        })
        if len(results) >= limit:
            break
    return results


# Browsing draws names from the real distro package indexes. These phrases
# describe types of desktop software, NOT a curated list of app/package names.
# APT searches package descriptions; DNF prefers packages advertising desktop
# launchers in its official repo file metadata.
BROWSE_APT_PATTERN = (
    "web browser|image editor|image manipulation|text editor|video player|"
    "media player|music player|audio player|terminal emulator|file manager|"
    "image viewer|document viewer|photo editor|graphic editor|graphics editor|"
    "email client|instant messag|office suite|desktop publishing|drawing program|"
    "painting program|video editor|screen recorder|desktop application|"
    "graphical interface|desktop environment|computer game"
)
# DNF5 repoquery emits *no per-package newline* unless the queryformat
# explicitly includes a literal \\n escape (which DNF5 expands itself).
# Without that delimiter, all results join into one unreadable row.
BROWSE_DNF_FILE = "/usr/share/applications/*.desktop"
BROWSE_DNF_GLOBS = (
    "*browser*", "*editor*", "*player*", "*viewer*", "*office*",
    "*graphics*", "*photo*", "*video*", "*terminal*", "*paint*", "*media*",
)
BROWSE_TERMS = (
    "browser", "image", "photo", "editor", "media", "music", "video",
    "graphics", "drawing", "terminal", "office", "document", "game",
    "mail", "chat", "player", "viewer", "desktop", "file manager",
)
BROWSE_BAD_SUMMARIES = (
    "documentation", "development files", "debugging symbols",
    "data files for", "shared library", "libraries for",
    "translation for", "language pack", "plugin for", "headers for",
)


def _browse_rank(row):
    """Prefer desktop-like names, not alphabetically early dependency packages."""
    name = row["appId"].lower()
    summary = row["summary"].lower()
    score = sum(3 for word in BROWSE_TERMS if word in summary)
    score += sum(2 for word in BROWSE_TERMS if word in name)
    score += 2 if not any(name.startswith(p) for p in ("gnome-", "kde-", "qt-", "gtk-")) else 0
    score += 1 if len(name) <= 20 else 0
    return -score, name


def _browse_results(kind, content):
    # Parse more candidates than a single page; rank before applying the
    # 240-entry display cap so package index ordering does not determine the UI.
    results = _rows(kind, content, limit=8000)
    filtered = [
        row for row in results
        if _is_visual_package(row["appId"])
        and row["summary"].strip()
        and not row["summary"].lower().startswith(BROWSE_BAD_SUMMARIES)
    ]
    return sorted(filtered, key=_browse_rank)[:SEARCH_LIMIT]


def browse(kind, cancelled=None):
    """Browse real graphical-looking packages without a typed search term.

    Does not create containers, install anything, or modify metadata.
    This is a relevance-ranked selection, NOT a claim of popular/download data.
    ``cancelled`` is an optional zero-argument predicate; when it returns true
    the in-flight repository query is killed and a RuntimeError is raised so a
    shutdown or superseding search is not blocked until the query timeout.
    """
    _identity(kind)
    if not ready(kind):
        raise CatalogNotReady("Repository not yet prepared. Select Enable repository.")
    if kind == "deb":
        output = _run(kind, ["apt-cache", "search", BROWSE_APT_PATTERN], timeout=90,
                      cancelled=cancelled)
    else:
        fmt = "--queryformat=%{name}\t%{summary}\t%{version}\t%{arch}\\n"
        query = [
            "dnf", "repoquery", "--available", "--latest-limit=1",
            fmt, "--file=" + BROWSE_DNF_FILE,
        ]
        try:
            output = _run(kind, query, timeout=120, cancelled=cancelled)
        except RepositoryQueryCancelled:
            raise
        except RuntimeError:
            # Some rpm metadata mirrors do not publish filelists to libdnf5;
            # fall back to real matching package names, never fake app cards.
            output = ""
        rows = _browse_results(kind, output)
        if rows:
            return rows
        # A DNF query can exit zero while returning no usable package rows.
        # Treat that as missing data and try the general name metadata query.
        output = _run(kind, [
            "dnf", "repoquery", "--available", "--latest-limit=1",
            fmt, *BROWSE_DNF_GLOBS,
        ], timeout=90, cancelled=cancelled)
    return _browse_results(kind, output)


def search(kind, query, cancelled=None):
    _identity(kind)
    if not ready(kind):
        raise CatalogNotReady("Repository not yet prepared. Select Enable repository.")
    if (not isinstance(query, str) or "\n" in query or "\r" in query
            or not SEARCH_RE.fullmatch(query.strip())):
        raise ValueError("Enter at least two letters or numbers to search packages.")
    query = query.strip()
    if kind == "deb":
        # APT accepts regexes; escape user input before passing as argv.
        output = _run(kind, ["apt-cache", "search", "--names-only", re.escape(query)],
                      cancelled=cancelled)
    else:
        # The glob is a single argv element, never passed through a shell.
        output = _run(kind, [
            "dnf", "repoquery", "--available", "--latest-limit=1",
            "--queryformat=%{name}\t%{summary}\t%{version}\t%{arch}\\n",
            "*" + query + "*"], cancelled=cancelled)
    return _rows(kind, output)


def package_info(kind, name, cancelled=None):
    """Re-query the exact package from the same repository as the transaction."""
    info = _identity(kind)
    validate_name(name)
    arch = platform.machine()
    allowed = {"x86_64": {"amd64", "all", "x86_64", "noarch"},
               "aarch64": {"arm64", "all", "aarch64", "noarch"}}.get(arch, set())
    if not allowed:
        raise RuntimeError("Unsupported host architecture.")
    if kind == "deb":
        text = _run(kind, ["apt-cache", "show", "--no-all-versions", name],
                    cancelled=cancelled)
        fields, last = {}, None
        for line in text.splitlines():
            if not line.strip() and fields:
                break
            if line[:1].isspace() and last:
                fields[last] += " " + line.strip()
            elif ": " in line:
                last, value = line.split(": ", 1)
                fields[last] = value
        if fields.get("Package") != name or not fields.get("Version"):
            raise RuntimeError("The Debian package is not available.")
        version = fields["Version"]
        pkg_arch = fields.get("Architecture", "unknown")
        summary = fields.get("Description", "")
        deps = fields.get("Depends", "")
        maintainer = fields.get("Maintainer", "")
    else:
        text = _run(kind, ["dnf", "repoquery", "--available", "--latest-limit=1",
                           "--queryformat=%{name}\t%{version}-%{release}\t%{arch}\t%{summary}\\n",
                           name], cancelled=cancelled)
        matches = [parts for line in text.splitlines()
                   if len(parts := line.split("\t", 3)) == 4
                   and parts[0] == name and parts[2] in allowed]
        if not matches:
            raise RuntimeError("The Fedora package is not available.")
        _, version, pkg_arch, summary = matches[0]
        deps, maintainer = "", ""
    if pkg_arch not in allowed:
        raise RuntimeError("This package has an incompatible architecture: " + pkg_arch)
    return {
        **info, "name": name, "application_name": name, "version": version,
        "architecture": pkg_arch, "description": summary[:300],
        "dependencies": deps[:500], "maintainer": maintainer[:160],
        "icon": "", "icon_name": "package-x-generic",
        "source": "Debian 13 repositories" if kind == "deb" else "Fedora 44 repositories",
        "install_method": "repository",
    }


# AppStream artwork is optional metadata only. Search/install must never rely on
# a logo being available. Debian's generated package pages contain matching
# component icons; many development/library/CLI packages have no AppStream icon.
APPSTREAM_BASE = "https://appstream.debian.org"
ICON_LOOKUP_LIMIT = 12
ICON_REQUEST_TIMEOUT = 3
MAX_METADATA_BYTES = 1024 * 1024
_NO_ICON_PARTS = ("-dev", "-dbg", "-dbgsym", "-doc", "-docs", "-data",
                  "-common", "-help", "-l10n", "-locale", "-lang", "-i18n",
                  "-translations", "-headers", "-test", "-tests")
_NO_ICON_PREFIXES = ("lib", "gir1.", "python3-", "perl-", "ruby-", "fonts-",
                     "golang-", "node-", "texlive-", "firmware-", "kernel-")


class _NoRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, msg, headers, newurl):
        raise ValueError("Unexpected AppStream redirect")


def _is_visual_package(name):
    """Heuristic for *artwork lookups*, not a claim that a package is a GUI."""
    if not isinstance(name, str) or not PACKAGE_RE.fullmatch(name):
        return False
    if name.lower().startswith(_NO_ICON_PREFIXES) and not name.lower().startswith("libreoffice"):
        return False
    parts = ("-" + name.lower() + "-")
    return not any(piece in parts for piece in (
        "-data-", "-dev-", "-dbg-", "-dbgsym-", "-doc-", "-docs-",
        "-common-", "-help-", "-locale-", "-l10n-", "-lang-",
        "-i18n-", "-translations-", "-headers-", "-tests-",
        "-test-", "-devel-", "-static-"
    ))


def _trusted_icon_url(src):
    if not isinstance(src, str) or len(src) > 850 or not src:
        return ""
    url = urllib.parse.urljoin(APPSTREAM_BASE + "/", src)
    parts = urllib.parse.urlsplit(url)
    # Never display arbitrary links embedded in untrusted HTML.
    if (parts.scheme != "https" or parts.netloc != "appstream.debian.org"
            or parts.username or parts.password or parts.query or parts.fragment):
        return ""
    pieces = parts.path.split("/")
    if (".." in pieces or "." in pieces
            or not parts.path.startswith("/media/pool/")
            or "/icons/" not in parts.path
            or not parts.path.lower().endswith(".png")):
        return ""
    return url


class _AppStreamIconHTML(HTMLParser):
    def __init__(self):
        super().__init__()
        self.icons = []

    def handle_starttag(self, tag, attrs):
        if tag != "img":
            return
        data = dict(attrs)
        url = _trusted_icon_url(data.get("src"))
        if url:
            self.icons.append(url)


def _debian_appstream_icon_fetch(name, deadline):
    """Deadline-aware fetch: a slow-drip server cannot park a worker
    forever (the overall deadline is checked between every chunk)."""
    if not _is_visual_package(name):
        return ""
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        return ""
    url = APPSTREAM_BASE + "/trixie/main/metainfo/" + urllib.parse.quote(name, safe="") + ".html"
    request = urllib.request.Request(
        url, headers={"Accept": "text/html", "User-Agent": "AppInstall/1.7 Discover icons"})
    try:
        opener = urllib.request.build_opener(_NoRedirects)
        with opener.open(request, timeout=min(ICON_REQUEST_TIMEOUT, remaining)) as response:
            if response.geturl() != url:
                return ""
            chunks, total = [], 0
            while total <= MAX_METADATA_BYTES:
                if time.monotonic() >= deadline:
                    return ""
                chunk = response.read(65536)
                if not chunk:
                    break
                chunks.append(chunk)
                total += len(chunk)
            data = b"".join(chunks)
        if len(data) > MAX_METADATA_BYTES:
            return ""
        parser = _AppStreamIconHTML()
        parser.feed(data.decode("utf-8"))
    except (OSError, ValueError, UnicodeError, urllib.error.URLError):
        return ""
    # 128x128 first if the service supplies it; PNG reliably works in Qt.
    return sorted(parser.icons, key=lambda x: ("128x128" not in x, "64x64" not in x))[0] if parser.icons else ""


@lru_cache(maxsize=768)
def _debian_appstream_icon(name):
    """Official Debian AppStream metadata for an *exact* package name.

    Fail closed and silently keep the letter if the metadata/icon is missing.
    No response can redirect to a different host or exceed the size cap.
    """
    return _debian_appstream_icon_fetch(name, time.monotonic() + 30)


_ICON_EXECUTOR = None
_ICON_EXECUTOR_LOCK = threading.Lock()


def _shared_icon_executor():
    """One bounded pool for the process: abandoned slow work is bounded by
    pool size instead of accumulating a fresh thread set per call."""
    global _ICON_EXECUTOR
    with _ICON_EXECUTOR_LOCK:
        if _ICON_EXECUTOR is None:
            from workers import BoundedExecutor
            _ICON_EXECUTOR = BoundedExecutor(max_workers=4, max_pending=64)
        return _ICON_EXECUTOR


def icons_for_results(rows):
    """Read-only best-effort artwork enrichment, bounded and off the GUI thread.

    Fedora entries use an icon only when the same named upstream application
    has a Debian AppStream icon; we do not assume package format equivalence.
    """
    candidates = []
    for row in rows:
        name = row.get("appId", "")
        if _is_visual_package(name) and name not in candidates:
            candidates.append(name)
        if len(candidates) == ICON_LOOKUP_LIMIT:
            break
    if not candidates:
        return {}
    icons = {}
    executor = _shared_icon_executor()
    deadline = time.monotonic() + 120
    try:
        tasks = {}
        for name in candidates:
            try:
                tasks[executor.submit(_debian_appstream_icon_fetch, name, deadline,
                                      key=name, timeout=max(0.0, deadline - time.monotonic()))] = name
            except (RuntimeError, OSError):
                pass
        for future in as_completed(tasks, timeout=max(0.0, deadline - time.monotonic())):
            try:
                url = future.result(timeout=max(0.0, deadline - time.monotonic()))
                if url:
                    icons[tasks[future]] = url
            except Exception:
                executor.cancel_key(tasks[future])
    except Exception:
        pass
    return icons
