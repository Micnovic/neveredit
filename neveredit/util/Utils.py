'''Some common (non-wx related) util functions'''
import sys

from PIL import Image, ImageEnhance

use_numeric = True

def iAmOnMac():
    return sys.platform == 'darwin'

def iAmOnLinux():
    return 'linux' in sys.platform

#for the below, you also need to change setup.py to exclude the correct package
#if you're building mac bundles

def getNumPy():
    from neveredit.util import numeric_compat
    return numeric_compat

def getLinAlg():
    import numpy.linalg
    return numpy.linalg

def resizeSquareImage(image,size):
    image = image.resize((size,size),Image.Resampling.LANCZOS)
    e = ImageEnhance.Sharpness(image)
    image = e.enhance(13)
    return image

