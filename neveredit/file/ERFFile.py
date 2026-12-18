import logging
logger = logging.getLogger("neveredit.file")

import sys,os
import pprint
import tempfile
import time

from neveredit.util import neverglobals
import neveredit.game.ResourceManager
from neveredit.file.NeverFile import NeverFile

class ERFKey:
    def __init__(self,n='',i=0,t=0,o=0,s=0):
        self.name = n
        self.id = i
        self.type = t
        self.offset = o
        self.size = s
        self.contents = None

    def getPrintableName(self):
        return self.name.strip('\0')
    
    def __str__(self):
        stringtype = neveredit.game.ResourceManager.ResourceManager\
                     .extensionFromResType(self.type)
        s = 'name: ' + self.name + ' id: ' + repr(self.id) + ' type: '\
            + stringtype + ' offset: ' + repr(self.offset) + ' size: '\
            + repr(self.size)
        return s

    def __repr__(self):
        return 'ERFKey(' + repr(self.name) + ',' + repr(self.id) + ',' + repr(self.type)\
               + ',' + repr(self.offset) + ',' + repr(self.size) + ')'

class ERFFile(NeverFile):
    """A class encapsulating a Bioware ERF file.
    This class contains two sets of data structures. One set is a flat
    structure that closely corresponds to the actual ERF file data as it
    is stored on disk. The other is a tree that corresponds to the conceptual
    structure of an ERF file. Given a file, this class first reads most
    of the flat structures from the file, and then constructs the tree in
    memory (while still reading some of the flat structure). It will delay
    reading the actual contents of the ERF file files until they are requested.
    Once build, clients can work with and modify the tree structure. When asked
    to save back to a file, this class will flatten the tree structures into
    its flat structures, then saves these to the file."""

    class RawContentWrapper:
        '''a class to give raw contents a "toFile" method for writing'''
        def __init__(self,rawContent):
            self.content = rawContent
            
        def toFile(self,f,offset):
            f.seek(offset)
            f.write(self.content)

    HEADERSIZE = 160
    
    def __init__(self,typ='ERF'):
        '''Create an empty erf file.
        @param typ: one of "ERF" (the default), "MOD", "SAV", "HAK" depending on the type
                    of erf to be created.
        '''
        NeverFile.__init__(self)
        self.filename = ""
        self.readFileHandle = None
        self.writeFileHandle = None
    
        self.languageCount = 0
        self.localizedStringSize = 0
        self.entryCount = 0
        self.offsetToLocalizedString = ERFFile.HEADERSIZE
        self.offsetToKeyList = ERFFile.HEADERSIZE
        self.offsetToResourceList = ERFFile.HEADERSIZE
        self.buildYear = time.localtime().tm_year - 1900
        self.buildDay = time.localtime().tm_yday
        self.descriptionRef = ""

        self.localizedStrings = {}
        
        self.entriesByType = {}
        self.entriesByNameAndType = {}

        self.version = 'V1.0'
        typ = typ.upper()
        if typ not in ["ERF","MOD","SAV","HAK"]:
            raise ValueError('invalid erf type ' + typ)
        self.type = typ + ' '
            
    def headerFromFile(self,f):
        NeverFile.headerFromFile(self,f)
        self.languageCount = self.dataHandler.readIntFile(f)
        self.localizedStringSize = self.dataHandler.readIntFile(f)
        self.entryCount = self.dataHandler.readIntFile(f)
        self.offsetToLocalizedString = self.dataHandler.readIntFile(f)
        self.offsetToKeyList = self.dataHandler.readIntFile(f)
        self.offsetToResourceList = self.dataHandler.readIntFile(f)
        self.buildYear = self.dataHandler.readIntFile(f)
        self.buildDay = self.dataHandler.readIntFile(f)
        self.descriptionRef = f.read(4)
        f.seek(116,1) #skip header padding

    def recalculateParams(self):
        """recalculate the offsets and sizes to be written to a file"""
        self.localizedStringSize = self.calcLocalizedStringsSize()
        self.languageCount = len(list(self.localizedStrings.keys()))
        self.entryCount = len(self.entriesByNameAndType)
        offset = ERFFile.HEADERSIZE
        offset += self.localizedStringSize
        self.offsetToKeyList = offset
        offset += self.calcKeyListSize()
        self.offsetToResourceList = offset

    def headerToFile(self):
        """output the header info of the ERF file"""
        typeBytes = self.type if isinstance(self.type, bytes) else self.type.encode('latin1')
        versionBytes = self.version if isinstance(self.version, bytes) else self.version.encode('latin1')
        self.writeFileHandle.write(typeBytes)
        self.writeFileHandle.write(versionBytes)
        self.dataHandler.writeIntFile(self.languageCount,self.writeFileHandle)
        self.dataHandler.writeIntFile(self.localizedStringSize,self.writeFileHandle)
        self.dataHandler.writeIntFile(self.entryCount,self.writeFileHandle)
        self.dataHandler.writeIntFile(self.offsetToLocalizedString,self.writeFileHandle)
        self.dataHandler.writeIntFile(self.offsetToKeyList,self.writeFileHandle)
        self.dataHandler.writeIntFile(self.offsetToResourceList,self.writeFileHandle)
        self.dataHandler.writeIntFile(self.buildYear,self.writeFileHandle)
        self.dataHandler.writeIntFile(self.buildDay,self.writeFileHandle)
        descriptionRef = self.descriptionRef if isinstance(self.descriptionRef, bytes) else self.descriptionRef.encode('latin1')
        self.writeFileHandle.write(descriptionRef)
        self.writeFileHandle.write(116 * b'\0')
            
    def readLocalizedStrings(self):
        """read the ERF localized string file section"""
        self.readFileHandle.seek(self.offsetToLocalizedString)
        for i in range(self.languageCount):
            (langID,s) = self.dataHandler.readLocalizedString(self.readFileHandle)
            self.localizedStrings[langID] = s

    def writeLocalizedStrings(self):
        """write the ERF localized string file section"""
        self.writeFileHandle.seek(self.offsetToLocalizedString)
        for s in self.localizedStrings:
            self.dataHandler.writeLocalizedStringFile(s,self.localizedStrings[s],self.writeFileHandle)
        
    def calcLocalizedStringsSize(self):
        """calculate the size the ERF localized string section will take"""
        s = 0
        for lID in self.localizedStrings:
            s += 8 #langID and size
            s += len(self.localizedStrings[lID])
        return s
    
    def readKeysAndResourceList(self):
        """read the key and resources ERF sections"""
        self.readFileHandle.seek(self.offsetToKeyList)
        keys = []
        for i in range(self.entryCount):
            k = ERFKey()
            k.name = self.dataHandler.readResRef(self.readFileHandle)#.strip('\0')
            k.id = self.dataHandler.readIntFile(self.readFileHandle)
            k.type = self.dataHandler.readWordFile(self.readFileHandle)
            self.readFileHandle.seek(2,1) #unused
            keys.append(k)
        self.readFileHandle.seek(self.offsetToResourceList)
        for k in keys:
            k.offset = self.dataHandler.readIntFile(self.readFileHandle)
            k.size = self.dataHandler.readIntFile(self.readFileHandle)
            #print 'found entry of type',self.typeToText(k.type)
            if k.type in list(self.entriesByType.keys()):
                self.entriesByType[k.type].append(k)
            else:
                self.entriesByType[k.type] = [k]
            if (k.name,k.type) in list(self.entriesByType.keys()):
                print('error, ',(k.name,k.type),'already present as key')
            self.entriesByNameAndType[(k.name,k.type)] = k

    def writeKeys(self):
        """write the key section of an ERF file"""
        self.writeFileHandle.seek(self.offsetToKeyList)
        entryList = [(int(x.id),x) for x in list(self.entriesByNameAndType.values())]
        entryList.sort()
        for e in entryList:
            k = e[1]
            self.dataHandler.writeResRef(k.name,self.writeFileHandle)
            self.dataHandler.writeIntFile(k.id,self.writeFileHandle)
            self.dataHandler.writeWordFile(k.type,self.writeFileHandle)
            self.writeFileHandle.write(2 * b'\0')

    def writeResourceList(self):
        """write the resource list section of an ERF file.
        Note that this should only be done AFTER the resources have been written,
        because we do not know their sizes and locations beforehand."""        
        self.writeFileHandle.seek(self.offsetToResourceList)
        entryList = [(int(x.id),x) for x in list(self.entriesByNameAndType.values())]
        entryList.sort()
        for e in entryList:
            k = e[1]
            self.dataHandler.writeIntFile(k.offset,self.writeFileHandle)
            self.dataHandler.writeIntFile(k.size,self.writeFileHandle)
    
    def calcKeyListSize(self):
        """calculate the size the key list will take up"""
        #the toolset writes lots of extra 0 bytes after the keys for some
        #reason, 8 for each entry. The game will happily load modules that
        #don't have this padding, but the toolset complains, so I'm now
        #padding, too, to make it shut up.
        return len(self.entriesByNameAndType) * 32 #24 is enough

    def calcResourceListSize(self):
        """calculate the size the resource list will take up"""
        return len(self.entriesByNameAndType) * 8
        
    def fromFile(self,fname):
        """initialize an ERF file from a file (does not initialize the files contained
        in this ERF file)."""
        logger.debug('fromFile("' + fname + '")')
        self.filename = fname
        self.readFileHandle = NeverFile.fromFile(self,fname)
        self.readLocalizedStrings()
        self.readKeysAndResourceList()

    def extractEntry(self,name):
        """
        extract an entry with the given name into a file with the same name in the current
        directory.
        @param name: the entry/file name to extract
        """
        key = neveredit.game.ResourceManager\
              .ResourceManager.keyFromName(name)
        entry = self.entriesByNameAndType[key]
        f = open(name.lower(),'wb')
        f.write(self.getRawEntryContents(entry))
        f.close()
        
    def extractAllEntries(self,verbose=False):
        '''extract all entries to be files in the current working directory.
        The files will have names of the form resref.ext.'''
        self.recalculateParams()
        for key,entry in self.entriesByNameAndType.items():
            fname = neveredit.game.ResourceManager\
                    .ResourceManager.nameFromKey(key)
            f = open(fname.lower(),'wb')
            f.write(self.getRawEntryContents(entry))
            f.close()
            if verbose:
                print(fname.lower())

    def writeEntries(self):
        """write the actual file entries of this ERF file. This method
        will ask the contents to write themselves by calling 'toFile' on
        them, because they may have changed without our knowledge. However,
        if the contents have never been read, this method will read them
        from the read file and write them out to the file being written,
        meaning that we can never write directly to the file we're reading
        (which is a good thing)."""
        offset = self.offsetToResourceList + self.calcResourceListSize()
        self.writeFileHandle.seek(offset)
        entryList = [(int(x.id),x) for x in list(self.entriesByNameAndType.values())]
        entryList.sort()
        for e in entryList:
            entry = e[1]
            if entry.contents:
                contents = self.getEntryContents(entry)
                contents.toFile(self.writeFileHandle,offset)
            else:
                contents = self.getRawEntryContents(entry)
                self.writeFileHandle.write(contents)
            entry.offset = offset
            entry.size = self.writeFileHandle.tell() - entry.offset
            offset += entry.size

    def saveToReadFile(self):
        """Write back out to the file that this ERF file was read from
        using an atomic temp-file replace in the same directory."""
        target = self.readFileHandle.name if self.readFileHandle else self.filename
        target_dir = os.path.dirname(os.path.abspath(target)) or '.'
        fd, tmp = tempfile.mkstemp(prefix='.neveredit_tmp_', suffix='.erf', dir=target_dir)
        os.close(fd)
        try:
            self.toFile(tmp)
            self.close()
            os.replace(tmp, target)
            self.filename = target
            self.readFileHandle = open(target, 'rb')
        except Exception:
            if os.path.exists(tmp):
                try:
                    os.unlink(tmp)
                except OSError:
                    pass
            raise

    def save_with_overrides(self, target_path=None, overrides=None, removals=None, progress_cb=None):
        """Atomically save this ERF archive with optional raw-byte overrides and removals.

        *overrides* maps ERF keys ``(padded_name, type_id)`` to ``bytes``.
        *removals* is an optional iterable of ERF keys to exclude from the saved
        archive (if a key appears in both *removals* and *overrides*, *overrides*
        wins).
        When *target_path* is ``None`` or equals ``self.filename``, the open
        archive is replaced atomically and its in-memory entry metadata and
        read handle are updated. When *target_path* is a different file
        (Save As), the live archive and its read handle are left untouched.
        """
        overrides = dict(overrides or {})
        removed_set = set(removals or ()) - set(overrides.keys())
        dest = os.path.abspath(os.fspath(target_path)) if target_path else os.path.abspath(self.filename)
        same_file = bool(self.filename) and os.path.abspath(self.filename) == dest
        dest_dir = os.path.dirname(dest) or '.'

        # Build an ordered snapshot of (orig_id, key, existing_entry)
        raw_ordered = []
        for key, entry in self.entriesByNameAndType.items():
            if key in removed_set:
                continue
            raw_ordered.append((int(entry.id), key, entry))
        raw_ordered.sort(key=lambda item: item[0])

        existing_keys = {key for _, key, _ in raw_ordered}
        for key in overrides:
            if key not in existing_keys:
                raw_ordered.append((len(raw_ordered), key, None))

        # Re-assign contiguous IDs 0..N-1 so key IDs stay compact after deletions
        ordered = [
            (new_eid, key, entry)
            for new_eid, (_old_eid, key, entry) in enumerate(raw_ordered)
        ]

        loc_size = sum(
            8 + len(val.encode('latin1') if isinstance(val, str) else val)
            for val in self.localizedStrings.values()
        )
        lang_count = len(self.localizedStrings)
        entry_count = len(ordered)
        offset_to_loc = ERFFile.HEADERSIZE
        offset_to_keys = offset_to_loc + loc_size
        offset_to_res = offset_to_keys + entry_count * 32
        data_offset = offset_to_res + entry_count * 8

        fd, tmp_path = tempfile.mkstemp(prefix='.neveredit_save_', suffix='.tmp', dir=dest_dir)
        os.close(fd)
        new_meta = {}
        try:
            with open(tmp_path, 'wb') as out:
                type_bytes = self.type if isinstance(self.type, bytes) else self.type.encode('latin1')
                ver_bytes = self.version if isinstance(self.version, bytes) else self.version.encode('latin1')
                out.write(type_bytes)
                out.write(ver_bytes)
                self.dataHandler.writeIntFile(lang_count, out)
                self.dataHandler.writeIntFile(loc_size, out)
                self.dataHandler.writeIntFile(entry_count, out)
                self.dataHandler.writeIntFile(offset_to_loc, out)
                self.dataHandler.writeIntFile(offset_to_keys, out)
                self.dataHandler.writeIntFile(offset_to_res, out)
                self.dataHandler.writeIntFile(self.buildYear, out)
                self.dataHandler.writeIntFile(self.buildDay, out)
                desc_ref = self.descriptionRef if isinstance(self.descriptionRef, bytes) else self.descriptionRef.encode('latin1')
                if len(desc_ref) < 4:
                    desc_ref = desc_ref + b'\0' * (4 - len(desc_ref))
                out.write(desc_ref[:4])
                out.write(116 * b'\0')

                out.seek(offset_to_loc)
                for lang_id, text in self.localizedStrings.items():
                    self.dataHandler.writeLocalizedStringFile(lang_id, text, out)

                out.seek(offset_to_keys)
                for eid, key, _ in ordered:
                    self.dataHandler.writeResRef(key[0], out)
                    self.dataHandler.writeIntFile(eid, out)
                    self.dataHandler.writeWordFile(key[1], out)
                    out.write(2 * b'\0')

                out.seek(data_offset)
                total = len(ordered)
                cur_offset = data_offset
                for idx, (eid, key, entry) in enumerate(ordered):
                    if key in overrides:
                        payload = bytes(overrides[key])
                    elif entry is not None:
                        payload = self.getRawEntryContents(entry)
                    else:
                        payload = b''
                    out.write(payload)
                    size = len(payload)
                    new_meta[key] = (eid, cur_offset, size)
                    cur_offset += size
                    if progress_cb is not None:
                        progress_cb(idx + 1, total)

                out.seek(offset_to_res)
                for _, key, _ in ordered:
                    _, off, sz = new_meta[key]
                    self.dataHandler.writeIntFile(off, out)
                    self.dataHandler.writeIntFile(sz, out)

                out.flush()
                os.fsync(out.fileno())

            if same_file:
                if self.readFileHandle:
                    self.readFileHandle.close()
                    self.readFileHandle = None
                os.replace(tmp_path, dest)
                self.filename = dest
                self.readFileHandle = open(dest, 'rb')
                for rem_key in removed_set:
                    self.entriesByNameAndType.pop(rem_key, None)
                    bucket = self.entriesByType.get(rem_key[1])
                    if isinstance(bucket, list):
                        bucket = [e for e in bucket if (e.name, e.type) != rem_key]
                        if bucket:
                            self.entriesByType[rem_key[1]] = bucket
                        else:
                            self.entriesByType.pop(rem_key[1], None)
                    elif bucket is not None and (bucket.name, bucket.type) == rem_key:
                        self.entriesByType.pop(rem_key[1], None)
                for key, (eid, off, sz) in new_meta.items():
                    entry = self.entriesByNameAndType.get(key)
                    if entry is None:
                        entry = ERFKey(key[0], eid, key[1], off, sz)
                        self.entriesByNameAndType[key] = entry
                        bucket = self.entriesByType.get(key[1])
                        if isinstance(bucket, list):
                            bucket.append(entry)
                        elif bucket is not None:
                            self.entriesByType[key[1]] = [bucket, entry]
                        else:
                            self.entriesByType[key[1]] = [entry]
                    else:
                        entry.id = eid
                        entry.offset = off
                        entry.size = sz
                self.entryCount = len(self.entriesByNameAndType)
            else:
                os.replace(tmp_path, dest)
        except Exception:
            if os.path.exists(tmp_path):
                try:
                    os.unlink(tmp_path)
                except OSError:
                    pass
            raise
        return dest
        
    def toFile(self,fname=''):
        """write this ERF to a file"""
        if len(fname) > 0:
            if self.readFileHandle and fname == self.readFileHandle.name:
                print('error, ERFFile cannot write to file it is reading from')
                return
            self.writeFileHandle = open(fname,'wb')
        self.recalculateParams()
        print(self.infoStr())
        self.headerToFile()
        self.writeLocalizedStrings()
        self.writeKeys()
        self.writeEntries() #do this first, so sizes & offsets are correct
        self.writeResourceList()
        self.writeFileHandle.flush()
        self.writeFileHandle.close()
        if self.filename:
            self.readFileHandle = open(self.filename,'rb')

    def reassignReadFile(self,fname):
        self.filename = fname
        self.readFileHandle = open(self.filename,'rb')

    def addFile(self,fname):
        """add another ERF file's entries to this one -
        skips localized strings and does not replace entries
        already present (as determined by their key).
        Note that this will save the file."""
        other = ERFFile()
        other.fromFile(fname)
        
        #don't use the localized strings from the file being added

        #update the entry list by adding entries from the other
        #file if they don't yet exist
        for (name,type),entry in other.entriesByNameAndType.items():
            if (name,type) not in list(self.entriesByNameAndType.keys()):
                entry.contents = ERFFile.RawContentWrapper(other.getRawEntryContents(entry))
                entry.id = len(self.entriesByNameAndType)
                self.entriesByNameAndType[(name,type)] = entry
                if type in list(self.entriesByType.keys()):
                    self.entriesByType[type].append(entry)
                else:
                    self.entriesByType[type] = [entry]

        #transfer contents to original file
        self.saveToReadFile()
        other.close()
        #force all entry contents to be re-interpreted
        for entry in list(self.entriesByNameAndType.values()):
            entry.contents = None

    def addRawResourceByName(self,name,r):
        self.addResourceByName(name,ERFFile.RawContentWrapper(r))
        
    def addResourceByName(self,name,r):
        key = neveredit.game.ResourceManager.ResourceManager.keyFromName(name)
        self.addResource(key,r)
        
    def addResource(self,key,r):
        entry = ERFKey()
        if key in self.entriesByNameAndType:
            entry.id = self.entriesByNameAndType[key].id
        else:
            entry.id = len(self.entriesByNameAndType)            
        entry.name = key[0]
        entry.type = key[1]
        entry.contents = r
        self.entriesByNameAndType[key] = entry
        bucket = self.entriesByType.get(key[1])
        if isinstance(bucket, list):
            self.entriesByType[key[1]] = [e for e in bucket if (e.name, e.type) != key] + [entry]
        elif bucket is not None and (bucket.name, bucket.type) != key:
            self.entriesByType[key[1]] = [bucket, entry]
        else:
            self.entriesByType[key[1]] = [entry]
        
    def close(self):
        """close all the read and write file this class might have opened."""
        if self.readFileHandle:
            self.readFileHandle.close()
        if self.writeFileHandle:
            self.writeFileHandle.close()

    def reOpenRead(self):
        """re-open the read file of this class in case it was closed."""
        if self.readFileHandle:
            self.readFileHandle = open(self.readFileHandle.name,'rb')
    
    def getReadFileName(self):
        """get the filename this class was read from."""
        return self.readFileHandle.name
    
    def getEntriesWithExtension(self,ext):
        """get all the entries that have a given extension.
        @param ext: the extension to look up
        @return: a list of ERFKey objects"""
        type = neveredit.game.ResourceManager\
               .ResourceManager.resTypeFromExtension(ext)
        try:
            temp = self.entriesByType[type]
            if not isinstance(temp,list):
                #then we have only one element, not in a list
                entry = [temp]
            else:
                entry = temp
        except KeyError:
            entry = []
        return entry

    def getEntryByNameAndExtension(self,name,ext):
        """get an entry with a specific name and extension (that's
        equivalent to looking up by key).
        @param name: the name to look up
        @param ext: the extension to look up
        @return: the ERFKey with this name and extension, None, if not in this file"""
        name += (16-len(name))*'\0'
        type = neveredit.game.ResourceManager\
               .ResourceManager.resTypeFromExtension(ext)
        return self.entriesByNameAndType.get((name,type), None)

    def getRawEntryContents(self,entry):
        """get the raw contents of a given entry as a byte string"""
        self.readFileHandle.seek(entry.offset)
        return self.readFileHandle.read(entry.size)
    
    def getEntryContents(self,entry):
        """get the contents of an entry as interpreted by the ResourceManager.
        This will not re-read them if they've already been read."""
        if not entry.contents:
            raw = self.getRawEntryContents(entry)
            c = neverglobals.getResourceManager()\
                .interpretResourceContents((entry.name,entry.type),raw)
            entry.contents = c
        return entry.contents

    def setEntryContents(self,entry,contents):
        """set the contents of an entry. Does a simple set."""
        entry.contents = contents
        
    def getKeyList(self):
        """Get a list of all keys stored in this ERF file."""
        return list(self.entriesByNameAndType.keys())

    def __iter__(self):
        """iterator through keys"""
        for key in self.entriesByNameAndType:            
            yield key
            
    def __getitem__(self,name):
        """return a resource in this ERF by name"""
        return self.getResourceByName(name)

    def getResourceByName(self,name):
        """return a resouce in this ERF by name"""
        key = neveredit.game.ResourceManager.ResourceManager.keyFromName(name)
        return self.getResource(key)

    def getResourceData(self,key):
        """get the raw data of an entry corresponding to the given key.
        Just like getRawEntryContents, but with a key interface."""
        extension = neveredit.game.ResourceManager.ResourceManager\
                    .extensionFromResType(key[1])
        return self.getRawEntryContents(self\
                                        .getEntryByNameAndExtension(key[0],
                                                                    extension))

    def getResource(self,key):
        """Get the contents of an entry specified by a key (Just like
        getEntryContents, but with a key)."""
        extension = neveredit.game.ResourceManager\
                    .ResourceManager.extensionFromResType(key[1])
        return self.getEntryContents(self.getEntryByNameAndExtension(key[0],
                                                                     extension))

    def getRawResource(self,key):
        """Get the raw bytes of an entry specified by a key"""
        extension = neveredit.game.ResourceManager\
                    .ResourceManager.extensionFromResType(key[1])
        return self.getRawEntryContents(self.getEntryByNameAndExtension(key[0],
                                                                     extension))
    def infoStr(self):
        s = 'erf type/version: ' + repr(self.type) + '/' + self.version + '\n'
        s += 'build year/day: ' + repr(self.buildYear + 1900) + '/' + repr(self.buildDay) + '\n'
        s += 'header size: ' + repr(self.offsetToLocalizedString) + '\n'
        s += 'erf description in ' + repr(self.languageCount) + ' languages, using '\
             + repr(self.localizedStringSize) + ' bytes' + '\n'
        s += 'erf has ' + repr(self.entryCount) + ' entries' + '\n'
        return s
    
    def __str__(self):
        s =  'ERFFile ' + self.filename + '\n'
        s += self.infoStr()
        s += self.descriptionRef + '\n'
        s += pprint.PrettyPrinter().pformat(self.localizedStrings)
        s += pprint.PrettyPrinter().pformat(self.entriesByNameAndType)
        return s
        
if __name__ == "__main__":
    if(len(sys.argv) >= 2):
        f = ERFFile()
        f.fromFile(sys.argv[1])
        print(f)
        if len(sys.argv) >= 3:
            f.toFile(sys.argv[2])
    else:
        print('usage:',sys.argv[0],'<filename>')



            
            
        
