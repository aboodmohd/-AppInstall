"""Lazy module loading for entry points that must import cheaply.

A LazyModule placeholder stands in for a sibling module until an attribute is
accessed. It then imports the real module once and delegates every later
attribute read/write to it, so `mock.patch.object` and normal attribute access
behave exactly as they did with an eager import.
"""
import importlib


class LazyModule:
    def __init__(self, name):
        object.__setattr__(self, '_lazy_name', name)
        object.__setattr__(self, '_lazy_module', None)

    def _load(self):
        module = object.__getattribute__(self, '_lazy_module')
        if module is None:
            module = importlib.import_module(object.__getattribute__(self, '_lazy_name'))
            object.__setattr__(self, '_lazy_module', module)
        return module

    def __getattr__(self, item):
        return getattr(self._load(), item)

    def __setattr__(self, key, value):
        if key.startswith('_lazy_'):
            object.__setattr__(self, key, value)
        else:
            setattr(self._load(), key, value)

    def __delattr__(self, key):
        delattr(self._load(), key)

    def __repr__(self):
        return f'<lazy module {object.__getattribute__(self, "_lazy_name")!r}>'


def lazy(name, namespace, alias=None):
    proxy = LazyModule(name)
    namespace[alias or name.split('.')[-1]] = proxy
    return proxy
