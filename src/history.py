"""In-process history of immutable file edits. Never overwrite a user file."""
from collections import OrderedDict
from hashlib import sha256
from pathlib import Path
from threading import RLock
from shutil import copyfile

_LOCK=RLock()
_LINKS=OrderedDict()


def fingerprint(path):
    digest=sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda:stream.read(1024*1024),b''):
            digest.update(chunk)
    return digest.digest()


def remember(source,target):
    source,target=Path(source).resolve(),Path(target).resolve()
    if source==target:
        return
    with _LOCK:
        _LINKS[target]=(source,fingerprint(source),fingerprint(target),None)
        while len(_LINKS)>256:
            _LINKS.popitem(last=False)


def restore(current,output,action):
    from project_io import staged
    src=Path(current).resolve()
    if not output or Path(output).suffix!=src.suffix:
        raise ValueError('Choose a new output of the same format')
    dst=Path(output).resolve()
    with _LOCK:
        if src not in _LINKS:
            raise ValueError('No session history. Supply an explicit snapshot with other_path')
        prev,prev_hash,src_hash,forward=_LINKS[src]
        if fingerprint(src)!=src_hash:
            raise ValueError('Score changed outside the session')
        if action=='undo':
            if prev is None:
                raise ValueError('No earlier version')
            chosen,expected=prev,prev_hash
            earlier=_LINKS.get(prev,(None,None,None,None))
            if earlier[2]!=prev_hash:
                earlier=(None,None,None,None)
            link=(earlier[0],earlier[1],expected,(src,src_hash,forward))
        else:
            if not forward:
                raise ValueError('No later version')
            chosen,expected,rest=forward
            link=(src,src_hash,expected,rest)
        with staged(dst) as tmp:
            copyfile(chosen,tmp)
            if fingerprint(tmp)!=expected:
                raise ValueError('Snapshot changed outside the session')
        _LINKS[dst]=link
        while len(_LINKS)>256:
            _LINKS.popitem(last=False)
    return dict(status='success',path=str(dst),restored_from=str(chosen))
