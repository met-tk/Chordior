"""Keep a Qt-based host's platform plugins out of the editor process."""
import os
import sys


# The editor uses NumPy for drawing. Avoid a BLAS worker pool per open view.
os.environ["OPENBLAS_NUM_THREADS"] = "1"
os.environ["MKL_NUM_THREADS"] = "1"
for _layout in ("Qt5", "Qt"):
    _plugins = os.path.join(sys._MEIPASS, "PyQt5", _layout, "plugins")
    if os.path.isdir(_plugins):
        os.environ["QT_QPA_PLATFORM_PLUGIN_PATH"] = os.path.join(_plugins, "platforms")
        break
# The renderer never creates an HWND, including for tooltips and menus.
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_FONT_DPI"] = "96"
os.environ["QT_SCALE_FACTOR"] = "1"
