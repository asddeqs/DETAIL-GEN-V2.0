"""Restore the locked local resvg renderer; no global install or scripts."""
import argparse
import base64
import hashlib
import io
import json
from pathlib import Path
import tarfile
import urllib.request


def install(lock, output):
    root=Path(output).resolve()
    if root.exists():raise ValueError('NEW_RENDERER_DIRECTORY_REQUIRED')
    root.mkdir(parents=True)
    records=json.loads(Path(lock).read_text('utf8'))
    for record in records:
        if record['name'] not in ('@resvg/resvg-js','@resvg/resvg-js-win32-x64-msvc'):
            raise ValueError('UNEXPECTED_RENDERER_PACKAGE')
        data=urllib.request.urlopen(record['tarball'],timeout=30).read()
        integrity='sha512-'+base64.b64encode(hashlib.sha512(data).digest()).decode()
        if integrity!=record['integrity'] or hashlib.sha256(data).hexdigest()!=record['sha256']:
            raise ValueError('RENDERER_ARCHIVE_SHA_MISMATCH')
        target=root/'node_modules'/record['name'];target.mkdir(parents=True)
        with tarfile.open(fileobj=io.BytesIO(data),mode='r:gz') as archive:
            for member in archive.getmembers():
                p=(target/Path(member.name).relative_to('package')).resolve()
                if not p.is_relative_to(target) or member.issym() or member.islnk():
                    raise ValueError('ARCHIVE_PATH_OR_LINK_FORBIDDEN')
                if member.isfile():
                    p.parent.mkdir(parents=True,exist_ok=True)
                    with p.open('xb') as stream:stream.write(archive.extractfile(member).read())
    return {'packages':len(records),'integrity':'VERIFIED','global_install':False}


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--lock',required=True);p.add_argument('--output',required=True);a=p.parse_args()
    print(json.dumps(install(a.lock,a.output)))
