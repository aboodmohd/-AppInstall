#!/usr/bin/env python3
"""Rootless Debian/Fedora package lifecycle for AppInstall. No host package writes."""
import configparser
import contextvars
import fcntl
import hashlib
import io
import json
import os
from pathlib import Path
import platform
import re
import shutil
import struct
import subprocess
import sys
import tarfile
import tempfile
from urllib.parse import urlparse
sys.path.insert(0,str(Path(__file__).resolve().parent))

from package_meta import require_backend_tools

SPECS = {'deb': ('debian-apps', 'docker.io/library/debian:13'),
         'rpm': ('fedora-apps', 'registry.fedoraproject.org/fedora:44')}
ENV = dict(os.environ, DBX_CONTAINER_MANAGER='podman', LC_ALL='C')
INSECURE_APT = re.compile(
    r'(?i)\b(?:trusted\s*[:=]\s*(?:yes|true|1|on|y|t)|allow[-_]?insecure|allow[-_]?weak|'
    r'allow[-_]?downgrade[-_]?to[-_]?insecure|check[-_]?date\s*[:=]\s*(?:no|false|0|off|n|f)|'
    r'check[-_]?valid[-_]?until\s*[:=]\s*(?:no|false|0|off|n|f))\b')
PROGRESS = contextvars.ContextVar('appinstall_progress',default=None)


def state_dir():
    return Path(os.environ.get('XDG_DATA_HOME', Path.home()/'.local/share'))/'appinstall/containers'


def command(args, **kwargs):
    reporter = PROGRESS.get()
    if reporter and 'input' not in kwargs:
        process = subprocess.Popen(args, env=ENV, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, **kwargs)
        chunks = []
        for line in iter(process.stdout.readline,b''):
            chunks.append(line); reporter(line.decode(errors='replace').rstrip())
        process.stdout.close()
        status = process.wait(); content = b''.join(chunks)
    else:
        kwargs.setdefault('timeout', 120)
        result = subprocess.run(args, env=ENV, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, **kwargs)
        status,content = result.returncode,result.stdout
    if status:
        raise RuntimeError(content.decode(errors='replace')[-12000:])
    return content


def archive(data, option, member=None):
    args = ['bsdtar', option, '-'] + ([member] if member else [])
    return command(args, input=data)


def deb_members(data):
    if not data.startswith(b'!<arch>\n'):
        raise ValueError('Invalid DEB archive')
    offset, members = 8, {}
    while offset < len(data):
        header = data[offset:offset+60]
        if len(header) != 60 or header[58:] != b'`\n':
            raise ValueError('Corrupt DEB member')
        size = int(header[48:58])
        name = header[:16].decode().strip().rstrip('/')
        offset += 60
        if size < 0 or offset+size > len(data):
            raise ValueError('Truncated DEB member')
        members[name] = data[offset:offset+size]
        offset += size + size % 2
    return members


def rpm_header(data, offset):
    if data[offset:offset+4] != b'\x8e\xad\xe8\x01':
        raise ValueError('Invalid RPM header')
    count, length = struct.unpack_from('>II', data, offset+8)
    start = offset+16+count*16
    end = start+length
    if count > 100000 or end > len(data):
        raise ValueError('Truncated RPM header')
    tags = {}
    for index in range(count):
        tag, kind, position, number = struct.unpack_from('>IIII', data, offset+16+index*16)
        if position >= length:
            raise ValueError('Invalid RPM offset')
        if kind in (6,8,9):
            strings = data[start+position:end].split(b'\0')
            tags[tag] = [value.decode(errors='replace') for value in strings[:number]]
    return tags, end


def inspect_package(file):
    path = Path(file).resolve(strict=True)
    kind = path.suffix.lower().lstrip('.')
    if kind not in SPECS:
        raise ValueError('Expected a .deb or .rpm file')
    require_backend_tools('bsdtar')
    data = path.read_bytes()
    if kind == 'deb':
        members = deb_members(data)
        if members.get('debian-binary') != b'2.0\n':
            raise ValueError('Unsupported DEB version')
        control = next((v for k,v in members.items() if k.startswith('control.tar')), None)
        payload = next((v for k,v in members.items() if k.startswith('data.tar')), None)
        if control is None or payload is None:
            raise ValueError('DEB has no control or payload archive')
        names = archive(control, '-tf').decode().splitlines()
        member = next((n for n in names if n.lstrip('./') == 'control'), None)
        if not member:
            raise ValueError('Missing DEB control metadata')
        fields = {}
        last = None
        for line in archive(control, '-xOf', member).decode().splitlines():
            if line.startswith(' ') and last:
                fields[last] += '\n'+line[1:]
            elif ':' in line:
                last,value = line.split(':',1); fields[last] = value.strip()
        name, version, arch = (fields.get(k,'') for k in ('Package','Version','Architecture'))
        description = fields.get('Description','')
        dependencies = fields.get('Pre-Depends','')+' '+fields.get('Depends','')
        maintainer = fields.get('Maintainer','')
        files = archive(payload, '-tf').decode().splitlines()
    else:
        if data[:4] != b'\xed\xab\xee\xdb':
            raise ValueError('Invalid RPM magic')
        _, end = rpm_header(data,96)
        tags, _ = rpm_header(data, (end+7)//8*8)
        get = lambda tag: tags.get(tag,[''])[0]
        name, version, arch = get(1000), get(1001)+'-'+get(1002), get(1022)
        description = get(1004)+'\n'+get(1005)
        dependencies = ', '.join(tags.get(1049,[]))
        maintainer = get(1015)
        files = archive(data,'-tf').decode().splitlines()
        payload = data
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9+_.-]*',name) or not version or not arch:
        raise ValueError('Missing or invalid package metadata')
    host = platform.machine()
    allowed = {'x86_64': {'amd64','x86_64'}, 'aarch64': {'arm64','aarch64'}}.get(host,set()) | {'all','noarch'}
    if arch not in allowed:
        raise ValueError('Unsupported package architecture: '+arch)
    blocked = ('/lib/modules/', '/boot/', '/systemd/system/', '/init.d/', '/udev/rules.d/')
    if any(any(part in '/'+file.lstrip('./') for part in blocked) for file in files):
        raise ValueError('System packages, kernel modules, drivers and services are unsupported.')
    application_name = name
    icon_name = ""
    desktopfiles = [item for item in files if item.endswith('.desktop') and '/applications/' in item]
    if desktopfiles:
        try:
            preview = configparser.ConfigParser(interpolation=None,strict=False)
            preview.read_string(archive(payload,'-xOf',desktopfiles[0]).decode())
            application_name = preview['Desktop Entry'].get('Name',name)
            icon_name = preview['Desktop Entry'].get('Icon','')
        except (configparser.Error,KeyError,UnicodeError):
            pass
    container,image = SPECS[kind]
    info = dict(file=str(path),kind=kind,name=name,version=version,architecture=arch,
                description=description,dependencies=dependencies.strip(),maintainer=maintainer,
                application_name=application_name,container=container,image=image,sha256=hashlib.sha256(data).hexdigest())
    icons = [f for f in files if re.search(r'/(?:icons|pixmaps)/.*\.(?:png|svg|xpm)$','/'+f)]
    packages = state_dir()/'packages'; packages.mkdir(parents=True,exist_ok=True)
    staged = packages/(info['sha256']+'.'+kind)
    if not staged.exists():
        try:
            fd = os.open(staged, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o644)
        except OSError:
            raise RuntimeError('A staged package with this name already exists.')
        with os.fdopen(fd, 'wb') as handle:
            handle.write(data)
    info['source'] = str(path); info['file'] = str(staged)
    info['icon'] = ''
    info['icon_name'] = icon_name
    if icons:
        cache = state_dir()/'previews'; cache.mkdir(parents=True,exist_ok=True)
        icon = cache/(info['sha256']+Path(icons[0]).suffix)
        imagebytes = archive(payload,'-xOf',icons[0])
        if len(imagebytes) < 8*1024*1024:
            if icon.is_symlink():
                pass  # never follow a planted link in the shared cache
            elif not icon.exists():
                fd = os.open(icon, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o644)
                with os.fdopen(fd, 'wb') as handle:
                    handle.write(imagebytes)
            if icon.is_file() and not icon.is_symlink():
                info['icon'] = str(icon)
    return info


def validate_apt_sources(sources):
    """Accept only official Debian sources with apt-secure verification enabled."""
    from urllib.parse import urlparse
    if INSECURE_APT.search(sources):
        raise RuntimeError('Container APT sources disable signature or date verification; review them manually before continuing.')
    urls=[];continuation=False
    for raw in sources.splitlines():
        line=raw.split('#',1)[0].rstrip()
        if not line:
            continuation=False;continue
        stripped=line.strip()
        if stripped.lower().startswith('uris:'):
            urls.extend(stripped.split(':',1)[1].split());continuation=True
        elif raw[:1].isspace() and continuation:
            urls.extend(stripped.split())
        else:
            continuation=False
            if re.match(r'^deb(?:-src)?\s',stripped):
                bracket=re.search(r'\[[^]]*\]',stripped)
                if bracket and INSECURE_APT.search(bracket.group(0)):
                    raise RuntimeError('Container APT sources disable signature verification; review them manually before continuing.')
                fields = re.sub(r'\[[^]]*\]','',stripped).split()
                if len(fields) > 1:
                    urls.append(fields[1])
    if any(urlparse(url).scheme not in ('http','https') or
           urlparse(url).hostname not in ('deb.debian.org','security.debian.org') or
           urlparse(url).path not in ('', '/', '/debian', '/debian-security')
           and not urlparse(url).path.startswith('/debian/')
           for url in urls):
        raise RuntimeError('Container contains an unknown APT repository; review it manually before continuing.')


class Engine:
    def __init__(self):
        if os.geteuid() == 0:
            raise RuntimeError('Run AppInstall as your normal user; containers must be rootless.')
        self.root = state_dir(); self.root.mkdir(parents=True,exist_ok=True)
        self.file = self.root/'registry.json'
        lock_fd = os.open(self.root/'operation.lock',
                          os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        self.lock = os.fdopen(lock_fd, 'w')
        fcntl.flock(self.lock,fcntl.LOCK_EX | fcntl.LOCK_NB)
        self.registry = json.loads(self.file.read_text()) if self.file.exists() else {}
        for record in self.registry.values():
            if not isinstance(record, dict):
                continue
            if record.get('status') in ('installing','removing','updating'):
                record['status']='needs-repair'
        self.save()

    def close(self):
        self.lock.close()

    def save(self):
        fd, name = tempfile.mkstemp(dir=self.file.parent, prefix='.registry-', suffix='.tmp')
        with os.fdopen(fd, 'w', encoding='utf-8') as handle:
            json.dump(self.registry, handle, indent=2)
        os.replace(name, self.file)

    def enter(self, info, args):
        return command(['distrobox','enter','--name',info['container'],'--no-tty','--',*args])

    def ensure(self, info):
        require_backend_tools('podman', 'distrobox', 'bsdtar')
        if command(['podman','info','--format','{{.Host.Security.Rootless}}']).strip() != b'true':
            raise RuntimeError('Podman must run rootless.')
        found = subprocess.run(['podman','container','exists',info['container']],env=ENV).returncode
        ownership = self.root/(info['container']+'.json')
        if found not in (0,1):
            raise RuntimeError('Cannot query Podman containers.')
        if not found and not ownership.exists():
            raise RuntimeError('A container with the reserved AppInstall name already exists and is not managed by AppInstall.')
        if found:
            home = self.root/'homes'/info['container']; home.mkdir(parents=True,exist_ok=True)
            packages = self.root/'packages'; packages.mkdir(exist_ok=True)
            command(['distrobox','create','--yes','--no-entry','--name',info['container'],
                     '--image',info['image'],'--home',str(home),
                     '--volume',str(packages)+':'+str(packages)+':ro'])
            ownership.write_text(json.dumps(dict(image=info['image'])))
        # Initialize Distrobox without a host root prompt.
        self.enter(info,['true'])
        if info['kind'] == 'deb' and info.get('install_method') == 'repository':
            paths = self.enter(info, ['find', '/etc/apt', '-maxdepth', '2', '-type', 'f']).decode().splitlines()
            for path in paths:
                if path.endswith(('.list', '.sources')):
                    validate_apt_sources(self.enter(info, ['cat', path]).decode())
        elif info['kind'] != 'deb':
            repos = self.enter(info,['dnf','repolist','--enabled']).decode()
            ids = [line.split()[0] for line in repos.splitlines() if line.strip() and not line.lower().startswith(('repo id','updating','repositories'))]
            if any(repo not in ('fedora','updates','fedora-cisco-openh264') for repo in ids):
                raise RuntimeError('Container contains unrecognized repositories. Review enabled repositories before continuing.\n'+repos)

    def key(self, info):
        return info['kind']+':'+info['name']

    def write_container_file(self, info, path, content):
        """Write a private file inside the Distrobox container via tee."""
        result = subprocess.run(
            ['distrobox', 'enter', '--name', info['container'], '--no-tty',
             '--', 'tee', path],
            input=content.encode(), env=ENV, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, timeout=60)
        if result.returncode:
            raise RuntimeError('Could not stage APT sources in container: ' +
                               result.stdout.decode(errors='replace')[-1200:])

    def apt_sources(self, info):
        """Build a private APT source tree inside the container.

        Only authenticated sources are copied. Vendor packages may add their
        own signed repositories; those remain usable for dependency resolution,
        while unsigned or malformed fragments cannot break local transactions.
        Host APT configuration is never disabled.
        """
        trusted = self.enter(
            info, ['mktemp', '-d', '/tmp/appinstall-apt-sources.XXXXXX']).decode().strip()
        if not trusted.startswith('/tmp/appinstall-apt-sources.'):
            raise RuntimeError('Could not create a private APT source directory.')
        candidates = [Path('/etc/apt/sources.list'),
                      Path('/etc/apt/sources.list.d/debian.sources'),
                      Path('/etc/apt/sources.list.d/ubuntu.sources')]
        candidates += sorted(Path('/etc/apt/sources.list.d').glob('*.list'))
        candidates += sorted(Path('/etc/apt/sources.list.d').glob('*.sources'))
        candidates = list(dict.fromkeys(candidates))
        written = 0
        for path in candidates:
            try:
                self.enter(info, ['test', '-f', str(path)])
                text = self.enter(info, ['cat', str(path)]).decode()
            except RuntimeError:
                continue
            safe = self.safe_apt_source(info, text)
            if not safe:
                continue
            name = path.name if written == 0 else f'{path.stem}-{written}{path.suffix}'
            self.write_container_file(info, trusted+'/'+name, safe)
            written += 1
        if not written:
            raise RuntimeError('No authenticated APT source found in the container. Restore its package repositories before installing.')
        return (['-o', 'Dir::Etc::sourceparts='+trusted,
                 '-o', 'Dir::Etc::sourcelist=-',
                 '-o', 'DPkg::Lock::Timeout=30'], trusted)

    def safe_apt_source(self, info, text):
        """Return source stanzas that are signed or from official Debian mirrors."""
        def official_debian(uri):
            parsed = urlparse(uri)
            allowed_paths = ('/debian', '/debian-security')
            return (parsed.hostname in ('deb.debian.org', 'security.debian.org')
                    and parsed.scheme in ('http', 'https')
                    and (parsed.path in allowed_paths
                         or parsed.path.startswith('/debian/')))

        def trusted_uri(uri):
            return urlparse(uri).scheme == 'https' or official_debian(uri)

        def has_keyring(value):
            value = '\n'.join(line for line in value.splitlines()
                              if not line.lstrip().startswith('#'))
            match = re.search(r'(?:Signed-By|signed-by)\s*[:=]\s*([^\s,\]]+)', value)
            if not match:
                return False
            path = match.group(1).strip().strip('"\'')
            if not path.startswith('/') or not re.search(r'(keyring|\.(gpg|asc)$)', path):
                return False
            try:
                self.enter(info, ['test', '-r', path])
                return True
            except RuntimeError:
                return False

        def uri_values(block):
            values, collecting = [], False
            for line in block.splitlines():
                match = re.match(r'^\s*URIs?:\s*(.*)$', line)
                if match:
                    values.extend(match.group(1).split())
                    collecting = True
                    continue
                if collecting and line[:1].isspace() and not re.match(r'^\s*\w+:', line):
                    values.extend(line.split())
                    continue
                collecting = False
            if not values and re.search(r'(?m)^\s*deb(?:\s|\[)', block):
                values = re.findall(r'https?://\S+', block)
            return values

        def trust(block):
            if not any(line.strip() and not line.lstrip().startswith('#')
                       for line in block):
                return False
            if INSECURE_APT.search(block):
                return False
            uris = uri_values(block)
            if not uris or not all(trusted_uri(uri) for uri in uris):
                return False
            return has_keyring(block) or all(official_debian(uri) for uri in uris)

        if '\n\n' in text or re.search(r'(?m)^\s*(Types|URIs|Suites|Components):', text):
            blocks = re.split(r'\n\s*\n', text)
            kept = '\n\n'.join(block for block in blocks if trust(block)).strip()
            return kept+'\n' if kept else ''
        kept = [line for line in text.splitlines()
                if line.lstrip().startswith('#') or trust(line)]
        if not any(line.strip() and not line.lstrip().startswith('#') for line in kept):
            return ''
        return '\n'.join(kept)+'\n'

    def apt(self, info, options, *args, source_dir=None):
        try:
            return self.enter(info, ['sudo', 'env', 'DEBIAN_FRONTEND=noninteractive',
                                     'apt-get', *options, *args])
        except RuntimeError as error:
            if 'dpkg was interrupted' in str(error).lower():
                raise RuntimeError(str(error) + '\nReview and complete dpkg configuration inside '
                                   + info['container'] + ' before retrying. Do not delete lock files.') from error
            raise

    def transaction(self, info):
        self.ensure(info)
        if info['kind'] == 'deb':
            options, source_dir = self.apt_sources(info)
            try:
                self.apt(info, options, 'update')
                return self.apt(info, options, '--simulate', '--no-remove', '--reinstall',
                                'install', info['file']).decode()
            finally:
                self.enter(info, ['rm', '-rf', '--', source_dir])
        previous = self.registry.get(self.key(info),{})
        operation = 'reinstall' if previous.get('version') == info['version'] else 'install'
        result = subprocess.run(['distrobox','enter','--name',info['container'],'--no-tty','--','sudo','dnf','--assumeno',operation,info['file']],env=ENV,stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
        text = result.stdout.decode(errors='replace')
        if result.returncode and 'Operation aborted' not in text and 'Is this ok' not in text:
            raise RuntimeError(text)
        return text

    def install(self, info, choose):
        if hashlib.sha256(Path(info['file']).read_bytes()).hexdigest() != info['sha256']:
            raise RuntimeError('Package changed after preview. Select it again.')
        key = self.key(info)
        previous = self.registry.get(key)
        self.registry[key] = dict(info,status='installing',exports=(previous or {}).get('exports',[]),icons=(previous or {}).get('icons',[]))
        self.save()
        try:
            already_installed = self._installed_version(info) == info['version']
            if not already_installed:
                if info['kind'] == 'deb':
                    options, source_dir = self.apt_sources(info)
                    try:
                        self.apt(info, options, '--assume-yes', '--no-remove',
                                 '--reinstall', 'install', info['file'])
                    finally:
                        self.enter(info, ['rm', '-rf', '--', source_dir])
                else:
                    self.enter(info,['sudo','dnf','--assumeyes',
                                     'reinstall' if previous and previous.get('version') == info['version'] else 'install',
                                     info['file']])
            if info['kind'] == 'deb':
                files = self.enter(info,['dpkg-query','-L',info['name']]).decode().splitlines()
            else:
                files = self.enter(info,['rpm','-ql',info['name']]).decode().splitlines()
            info['installed_files'] = files
            entries = self.visible_entries(info, files)
            selected = choose(entries) if entries else None
            exports = self.export(info,selected) if selected else []
            self.registry[key] = dict(info,status='installed',desktop=selected,candidates=entries,exports=exports,launch_verified=False)
            self.save()
            return self.registry[key]
        except BaseException:
            self.registry[key]['status'] = 'needs-repair'
            self.save()
            raise

    # ── Signed-distribution repository installs discovered by APT/DNF ──
    def _checked_repository_info(self, info):
        """Refresh the exact package identity immediately before a transaction."""
        import repository_catalog
        kind = info.get("kind")
        name = repository_catalog.validate_name(info.get("name"))
        if kind not in SPECS or info.get("install_method") != "repository":
            raise RuntimeError("Not a repository-backed DEB/RPM package.")
        container, image = SPECS[kind]
        if info.get("container") != container or info.get("image") != image:
            raise RuntimeError("Package container identity changed.")
        actual = repository_catalog.package_info(kind, name)
        if actual["version"] != info.get("version") or \
                actual["architecture"] != info.get("architecture"):
            raise RuntimeError("Repository package version or architecture changed. "
                               "Search again and review the updated package.")
        return actual

    def transaction_repository(self, info):
        """Set up and display the actual APT/DNF transaction before installation."""
        self.ensure(info)
        self._checked_repository_info(info)
        name = info["name"]
        if info["kind"] == "deb":
            return self.enter(info, ["sudo", "apt-get", "--simulate",
                                    "--no-remove", "install", name]).decode()
        result = subprocess.run(
            ["distrobox", "enter", "--name", info["container"], "--no-tty",
             "--", "sudo", "dnf", "--assumeno", "install", name],
            env=ENV, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=120)
        preview = result.stdout.decode(errors="replace")
        if result.returncode and not any(x in preview.lower()
                                           for x in ("operation aborted", "is this ok",
                                                     "operation cancelled", "transaction summary")):
            raise RuntimeError(preview[-12000:])
        return preview

    def install_repository(self, info, choose):
        """Install the reviewed repository name, never a shell command or a URL."""
        self.ensure(info)
        self._checked_repository_info(info)
        key = self.key(info)
        previous = self.registry.get(key)
        if previous and previous.get("status") == "installed":
            raise RuntimeError("This package is already managed by AppInstall.")
        self.registry[key] = dict(info, status="installing",
                                  exports=(previous or {}).get("exports", []),
                                  icons=(previous or {}).get("icons", []))
        self.save()
        try:
            if info["kind"] == "deb":
                self.enter(info, ["sudo", "env", "DEBIAN_FRONTEND=noninteractive",
                                  "apt-get", "--assume-yes", "--no-remove",
                                  "install", info["name"]])
                files = self.enter(info, ["dpkg-query", "-L", info["name"]]).decode().splitlines()
            else:
                self.enter(info, ["sudo", "dnf", "--assumeyes",
                                  "install", info["name"]])
                files = self.enter(info, ["rpm", "-ql", info["name"]]).decode().splitlines()
            entries = self.visible_entries(info, files)
            selected = choose(entries) if entries else None
            exports = self.export(info, selected) if selected else []
            record = dict(info, status="installed", desktop=selected, candidates=entries,
                          exports=exports, launch_verified=False)
            self.registry[key] = record
            self.save()
            return record
        except BaseException:
            self.registry[key]["status"] = "needs-repair"
            self.save()
            raise

    def visible_entries(self, info, files):
        entries = []
        for path in files:
            if not (path.startswith('/') and path.endswith('.desktop') and '/applications/' in path):
                continue
            parser = configparser.ConfigParser(interpolation=None,strict=False)
            try:
                parser.read_string(self.enter(info,['cat',path]).decode())
                meta = parser['Desktop Entry']
                if (meta.get('Type','Application') == 'Application' and
                    meta.get('NoDisplay','false').lower() != 'true' and
                    meta.get('Hidden','false').lower() != 'true' and meta.get('Exec')):
                    entries.append(path)
            except (configparser.Error,KeyError,UnicodeError):
                continue
        return entries

    def export(self, info, desktop):
        try:
            return self._export(info, desktop)
        except BaseException:
            key = self.key(info)
            if key in self.registry:
                record = self.registry[key]
                record['status'] = 'needs-repair'
                # An export can fail after the launcher was produced but before
                # ownership was recorded. Recover only launchers that carry our
                # verified container command; never touch unrelated entries.
                recovered, recovered_icons = self._recover_partial_export(info, desktop, record)
                if recovered:
                    record['exports'] = recovered
                if recovered_icons:
                    previous = {item['path']: item for item in record.get('icons', [])}
                    previous.update({item['path']: item for item in recovered_icons})
                    record['icons'] = list(previous.values())
                self.save()
            raise

    @staticmethod
    def _verified_generated(path, info):
        """Only accept an exact Distrobox export command for this container."""
        try:
            text = path.read_text()
        except (OSError, UnicodeError):
            return False
        try:
            import configparser as _cp
            parser = _cp.ConfigParser(interpolation=None, strict=False)
            parser.optionxform = str
            parser.read_string(text)
            value = parser['Desktop Entry'].get('Exec', '')
            tokens = __import__('shlex').split(value)
        except Exception:
            return False
        if any(ch in value for ch in ('|', ';', '`', '$(', '>', '<', '&')):
            return False
        if len(tokens) < 4 or Path(tokens[0]).name not in ('distrobox-enter', 'distrobox'):
            return False
        try:
            index = tokens.index('-n') if '-n' in tokens else tokens.index('--name')
        except ValueError:
            return False
        if index + 1 >= len(tokens) or tokens[index + 1] != info['container']:
            return False
        # The command after -- must be a path owned by this package's recorded
        # desktop file, not an arbitrary executable chosen in the launcher.
        marker = tokens.index('--') if '--' in tokens else -1
        if marker < 0 or marker + 1 >= len(tokens):
            return False
        target = Path(tokens[marker + 1])
        files = info.get('installed_files')
        if isinstance(files, (list, tuple)) and files:
            return str(target) in files
        return target.is_absolute() and '/applications/' not in str(target)

    def _recover_partial_export(self, info, desktop, record=None):
        apps = Path(os.environ.get('XDG_DATA_HOME', Path.home()/'.local/share'))/'applications'
        predicted = apps/(info['container']+'-'+Path(desktop).name)
        exports = []
        owned = {item['path']: item['sha256'] for item in (record or {}).get('exports', [])}
        if predicted.is_file() and not predicted.is_symlink() and \
                self._verified_generated(predicted, info):
            try:
                digest = hashlib.sha256(predicted.read_bytes()).hexdigest()
                if str(predicted) not in owned or owned[str(predicted)] == digest:
                    exports = [dict(path=str(predicted), sha256=digest)]
            except OSError:
                pass
        if not exports:
            # No verified launcher: never claim icons from this failed attempt.
            return [], []
        icons = []
        iconroot = apps.parent/'icons'
        before = getattr(self, '_partial_icons_before', {})
        try:
            declared = __import__('configparser').ConfigParser(
                interpolation=None, strict=False)
            declared.optionxform = str
            declared.read_string(predicted.read_text())
            names = {Path(declared['Desktop Entry'].get('Icon', '')).name,
                     Path(info.get('icon_name', '')).name}
        except Exception:
            names = set()
        names.discard('')
        if iconroot.exists() and names:
            for icon in iconroot.rglob('*'):
                if not icon.is_file() or icon.is_symlink() or str(icon) in before:
                    continue
                if icon.stem not in names:
                    continue
                try:
                    icons.append(dict(path=str(icon),
                                      sha256=hashlib.sha256(icon.read_bytes()).hexdigest()))
                except OSError:
                    continue
        return exports, icons

    def _installed_version(self, info):
        try:
            if info['kind'] == 'rpm':
                value = self.enter(info, ['rpm', '-q', '--qf',
                                          '%{VERSION}-%{RELEASE}', info['name']])
            else:
                value = self.enter(info, ['dpkg-query', '-W', '-f=${Version}',
                                          info['name']])
        except (OSError, ValueError, IndexError, AttributeError, TypeError, RuntimeError):
            return ''
        lines = [line for line in value.decode(errors='replace').splitlines() if line.strip()]
        if len(lines) != 1 or not re.fullmatch(r'[0-9][A-Za-z0-9._+~:^:-]{0,159}', lines[0].strip()):
            return ''
        return lines[0].strip()

    def _export(self, info, desktop):
        apps = Path(os.environ.get('XDG_DATA_HOME',Path.home()/'.local/share'))/'applications'
        apps.mkdir(parents=True,exist_ok=True)
        iconroot0 = apps.parent/'icons'
        self._partial_icons_before = (
            {str(p): p.read_bytes() for p in iconroot0.rglob('*') if p.is_file()}
            if iconroot0.exists() else {})
        # Supported Distrobox exporter prefixes its desktop ID with the container.
        predicted = apps/(info['container']+'-'+Path(desktop).name)
        owned = {p['path']:p['sha256'] for p in self.registry.get(self.key(info),{}).get('exports',[])}
        adopted = False
        if predicted.exists() and (str(predicted) not in owned or hashlib.sha256(predicted.read_bytes()).hexdigest() != owned[str(predicted)]):
            if str(predicted) not in owned and self._verified_generated(predicted, info):
                # A previous attempt produced this launcher but failed before
                # recording ownership. Adopt it rather than forcing a reinstall.
                owned[str(predicted)] = hashlib.sha256(predicted.read_bytes()).hexdigest()
                adopted = True
            else:
                raise RuntimeError('An unrelated or modified launcher already exists: '+str(predicted))
        def managed(p):
            return p.is_file() and not p.is_symlink()
        before = {str(p):p.read_bytes() for p in apps.glob('*.desktop') if managed(p)}
        # Preserve icon ownership as well: exporter icons may be shared by apps.
        iconroot = apps.parent/'icons'
        icon_paths = [p for p in iconroot.rglob('*') if p.is_file()] if iconroot.exists() else []
        iconbefore = {str(p):p.read_bytes() for p in icon_paths}
        self._partial_icons_before = iconbefore
        try:
            self.enter(info,['distrobox-export','--app',desktop,'--export-label','none'])
        except BaseException:
            # Keep a verified AppInstall-generated launcher so export() can
            # record ownership; remove an unverified partial file instead.
            if predicted.exists() and str(predicted) not in before:
                try:
                    generated = 'distrobox-enter' in predicted.read_text() and \
                                info['container'] in predicted.read_text()
                except OSError:
                    generated = False
                if not generated:
                    predicted.unlink()
            raise
        changed = []
        for p in apps.glob('*.desktop'):
            if not managed(p):
                continue
            try:
                if str(p) not in before or p.read_bytes() != before[str(p)]:
                    changed.append(p)
            except OSError:
                continue
        exports = []
        for path in changed:
            content = path.read_bytes()
            if str(path) in before and str(path) not in owned:
                path.write_bytes(before[str(path)])
                raise RuntimeError('Exporter attempted to overwrite an unrelated launcher; it was restored.')
            exports.append(dict(path=str(path),sha256=hashlib.sha256(content).hexdigest()))
        iconchanges = []
        for icon in icon_paths:
            if not icon.is_file(): continue
            content = icon.read_bytes()
            if str(icon) in iconbefore:
                if content != iconbefore[str(icon)]:
                    icon.write_bytes(iconbefore[str(icon)])
                continue
            iconchanges.append(dict(path=str(icon),sha256=hashlib.sha256(content).hexdigest()))
        if predicted.exists() and (not exports or adopted) and not any(
                e['path'] == str(predicted) for e in exports):
            exports.append(dict(path=str(predicted),
                                sha256=hashlib.sha256(predicted.read_bytes()).hexdigest()))
        if not exports:
            raise RuntimeError('Distrobox did not produce an application launcher.')
        import launch_monitor
        for entry in exports:
            path=Path(entry['path'])
            try:
                value = launch_monitor.desktop_values(path.read_text()).get('Exec')
            except OSError:
                continue
            if value:
                spec=launch_monitor.wrap_desktop(self.key(info),path,info['kind'],container=info['container'],source_desktop=desktop,package=info['name'])
                entry['sha256']=spec['desktop_hash']
        previous_icons = self.registry.get(self.key(info),{}).get('icons',[])
        info['icons'] = list({item['path']:item for item in previous_icons+iconchanges}.values())
        key = self.key(info)
        if key in self.registry:
            self.registry[key].update(exports=exports,icons=info['icons'],desktop=desktop)
            self.save()
        return exports

    def uninstall(self,key, cleanup=()):
        import diagnostics_core
        cleanup = diagnostics_core.validate_cleanup(key, cleanup)
        info = self.registry[key]; info['status']='removing'; self.save()
        try:
            if info['kind'] == 'deb':
                self.enter(info,['sudo','apt-get','--assume-yes','remove',info['name']])
            else:
                self.enter(info,['sudo','dnf','--assumeyes','--setopt=clean_requirements_on_remove=False','remove',info['name']])
            for item in info.get('exports',[])+info.get('icons',[]):
                path = item['path']
                if any(path==other['path'] for otherkey,record in self.registry.items()
                       if otherkey!=key and isinstance(record, dict)
                       for other in record.get('icons',[])+record.get('exports',[])
                       if isinstance(other, dict) and 'path' in other):
                    continue
                p = Path(path)
                if p.is_file() and hashlib.sha256(p.read_bytes()).hexdigest() == item['sha256']:
                    p.unlink()
            # Only verified per-app AppInstall launch history can be cleaned.
            # Containers can host multiple apps, and are never deleted here.
            for path in cleanup:
                if path not in diagnostics_core.allowed_cleanup_paths(key):
                    raise RuntimeError('Managed cleanup path changed during uninstall.')
                p = Path(path)
                if p.is_dir() and not p.is_symlink():
                    import shutil; shutil.rmtree(p)
            del self.registry[key]; self.save()
            import launch_monitor
            launch_monitor.update_registry(key,None)
        except BaseException:
            info['status']='needs-repair'; self.save(); raise

    def launch(self,key):
        info = self.registry[key]
        if not info.get('exports'):
            raise RuntimeError('This package has no exported graphical application.')
        import diagnostics_core
        return diagnostics_core.open_application(key)

    def container_health(self, key):
        """Health report for one registered container app (deb/rpm).

        Returns a dict with per-check booleans, an issues list and a healthy
        flag. Every check degrades gracefully when podman/distrobox are
        unavailable — a missing binary never crashes the report.
        """
        info = self.registry[key]
        checks = {
            'container_exists': False,
            'container_responsive': False,
            'exports_intact': True,
        }
        issues = []

        found = subprocess.run(['podman','container','exists',info['container']],
                               env=ENV).returncode
        checks['container_exists'] = (found == 0)
        if not checks['container_exists']:
            issues.append('Container '+info['container']+' does not exist')

        if checks['container_exists']:
            try:
                result = subprocess.run(['distrobox','enter','--name',info['container'],
                                         '--no-tty','--','true'],
                                        env=ENV, capture_output=True, timeout=30)
                checks['container_responsive'] = (result.returncode == 0)
            except (subprocess.TimeoutExpired, OSError):
                checks['container_responsive'] = False
            if not checks['container_responsive']:
                issues.append('Container '+info['container']+' is not responding')

        # Exports intact: every recorded launcher still exists and matches hash.
        for entry in info.get('exports', []):
            path = Path(entry['path'])
            if not path.is_file():
                checks['exports_intact'] = False
                issues.append('Exported launcher missing: '+entry['path'])
                continue
            if hashlib.sha256(path.read_bytes()).hexdigest() != entry['sha256']:
                checks['exports_intact'] = False
                issues.append('Exported launcher modified: '+entry['path'])

        return dict(key=key, checks=checks, issues=issues, healthy=not issues)
