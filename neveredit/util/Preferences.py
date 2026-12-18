"""The neveredit preferences system."""
import logging
logger = logging.getLogger("neveredit")

import os,os.path,sys

from neveredit.util import Utils
from neveredit.util import plistlib

globalPrefs = None

# The Enhanced Edition ships its key files in data/, not at the install root.
MAC_DEFAULT_NWN_DIR = '/Applications/Neverwinter Nights Enhanced Edition'
WINDOWS_DEFAULT_NWN_DIR = r'C:\Program Files (x86)\Steam\steamapps\common\Neverwinter Nights'
LINUX_DEFAULT_NWN_DIR = os.path.expanduser(
    '~/.local/share/Steam/steamapps/common/Neverwinter Nights'
)


def default_pref_path(platform=None, env=None, home=None):
    """Return the platform-appropriate preferences file path."""
    plat = sys.platform if platform is None else platform
    environ = os.environ if env is None else env
    home_dir = home or environ.get('HOME') or os.path.expanduser('~')

    if plat == 'darwin':
        return os.path.join(
            home_dir, 'Library', 'Application Support', 'Neveredit', 'preferences.plist',
        )
    if plat.startswith('win'):
        appdata = environ.get('APPDATA')
        if appdata:
            return os.path.join(appdata, 'Neveredit', 'preferences.plist')
        return os.path.join(home_dir, 'AppData', 'Roaming', 'Neveredit', 'preferences.plist')
    if 'linux' in plat:
        legacy = os.path.join(home_dir, '.neveredit')
        if os.path.isfile(legacy):
            return legacy
        xdg = environ.get('XDG_CONFIG_HOME') or os.path.join(home_dir, '.config')
        return os.path.join(xdg, 'neveredit', 'preferences.plist')
    return os.path.join(home_dir, 'neveredit.prefs')


def default_nwn_dir(platform=None):
    """Return the fallback NWN installation directory for *platform*."""
    plat = sys.platform if platform is None else platform
    if plat == 'darwin':
        return MAC_DEFAULT_NWN_DIR
    if plat.startswith('win'):
        return WINDOWS_DEFAULT_NWN_DIR
    if 'linux' in plat:
        return LINUX_DEFAULT_NWN_DIR
    return MAC_DEFAULT_NWN_DIR


def getPreferences():
    """Get the gloal prefs object. Load it if non-existent.
    @return: the global preferences object.
    """
    global globalPrefs
    if not globalPrefs:
        globalPrefs = Preferences()
        globalPrefs.load()
    return globalPrefs

class Preferences:
    """A class to load and store user level cross-platform
    preferences for neveredit."""
    def __init__(self):
        self.prefPath = default_pref_path()

        # Updated to include preferences for control of the model
        # window.
        self.values = {'NWNAppDir':None,
                       'ScriptAntiAlias':False,
                       'ScriptAutoCompile':True,
                       "DefaultLocStringLang":0,        # english=0
                       'FileHistory':[],
                       'GLW_UP':'w',
                       'GLW_DOWN': 's',
                       'GLW_RIGHT': 'e',
                       'GLW_LEFT': 'q',
                       'LastModuleDir':'',
                       'ExtractDir':'',
                       'RecentModules':[],
                       'LastResourceFilter':'',
                        'LastSourceFilter':'module',
                        'ScriptCompilerPath':''}


    def __getitem__(self,key):
        return self.values[key]

    def __setitem__(self,key,value):
        self.values[key] = value
        
    def load(self):
        '''Load preferences from their standard location.'''
        #defaults
        if not self.values['NWNAppDir']:
            self['NWNAppDir'] = default_nwn_dir()

        if os.path.exists(self.prefPath):
            try:
                pl = plistlib.Plist.fromFile(self.prefPath)
                for key in self.values:
                    if key in pl:
                        self.values[key] = getattr(pl,key)
            except:
                #could be out of date or malformed
                logger.exception("while reading preferences file")
                
                
    def save(self):
        '''Save the current preferences settings.'''
        parent = os.path.dirname(self.prefPath)
        if parent:
            os.makedirs(parent, exist_ok=True)
        pl = plistlib.Plist()
        pl.update(self.values)
        pl.write(self.prefPath)

    def update(self,valueDict):
        self.values.update(valueDict)
        

