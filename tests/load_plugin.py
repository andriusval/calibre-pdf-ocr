# Gives the repository folder the package name of the plugin, because calibre loads it as calibre_plugins.pdf_ocr.

import os
import sys
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for name, path in (('calibre_plugins', []), ('calibre_plugins.pdf_ocr', [ROOT])):
    if name not in sys.modules:
        module = types.ModuleType(name)
        module.__path__ = path
        sys.modules[name] = module
