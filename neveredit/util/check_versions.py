"""Report the availability of neveredit's runtime dependencies."""

import logging
import sys

logger = logging.getLogger('neveredit')
logger.info('Platform: %s', sys.platform)
logger.info('Python version: %s', sys.version)
logger.info('Python command: %s', sys.executable)

failed = False

for module_name, package_name in [
    ('numpy', 'numpy'),
    ('PIL', 'Pillow'),
]:
    try:
        module = __import__(module_name)
        logger.info('%s version: %s', package_name, getattr(module, '__version__', 'unknown'))
    except ImportError:
        logger.error('could not import %s - please install %s', module_name, package_name,
                     exc_info=True)
        failed = True

# Optional: only needed by the graphical editor and the 3D views.
for module_name, package_name in [('wx', 'wxPython'), ('OpenGL', 'PyOpenGL')]:
    try:
        module = __import__(module_name)
        logger.info('%s version: %s', package_name, getattr(module, '__version__', 'unknown'))
    except ImportError:
        logger.warning('%s is not installed (only needed by the GUI)', package_name)

if failed:
    logger.error('Please install the missing packages reported above')
