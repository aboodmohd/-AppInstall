"""Default isolation for tests imported through unittest or pytest."""
import atexit
import os
from pathlib import Path
import tempfile


_sandbox = tempfile.TemporaryDirectory(prefix='appinstall-test-home-')
atexit.register(_sandbox.cleanup)
SANDBOX = Path(_sandbox.name)
for variable, relative in (
    ('HOME', 'home'),
    ('XDG_DATA_HOME', 'data'),
    ('XDG_CONFIG_HOME', 'config'),
    ('XDG_CACHE_HOME', 'cache'),
    ('XDG_STATE_HOME', 'state'),
    ('XDG_RUNTIME_DIR', 'run'),
    ('APPINSTALL_APP_RUNTIME', 'application-runtime'),
):
    directory = SANDBOX / relative
    directory.mkdir(mode=0o700)
    os.environ[variable] = str(directory)

# An inherited remote Podman connection would bypass the disposable XDG root.
for variable in ('CONTAINER_HOST', 'CONTAINER_CONNECTION', 'CONTAINERS_STORAGE_CONF'):
    os.environ.pop(variable, None)
