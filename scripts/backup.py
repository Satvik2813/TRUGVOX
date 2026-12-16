"""Consistent SQLite backup and checksum-verified media archive. Restore to NEW directory only."""
import argparse
import hashlib
import json
import sqlite3
import tempfile
import zipfile
from contextlib import closing
from pathlib import Path

def backup(source, target):
    source, target = Path(source), Path(target)
    if target.exists():
        raise ValueError('Backup destination already exists')
    with tempfile.TemporaryDirectory() as tmp:
        snapshot = Path(tmp) / 'trugvox.db'
        with closing(sqlite3.connect(source / 'trugvox.db')) as live, closing(sqlite3.connect(snapshot)) as dest:
            live.backup(dest)
        files = {'trugvox.db': snapshot.read_bytes()}
        with closing(sqlite3.connect(snapshot)) as c:
            for name, checksum in c.execute('SELECT media,checksum FROM complaints WHERE media IS NOT NULL'):
                raw = (source / 'media' / name).read_bytes()
                if hashlib.sha256(raw).hexdigest() != checksum:
                    raise ValueError('Media integrity check failed')
                files['media/' + name] = raw
        manifest = {name: hashlib.sha256(raw).hexdigest() for name, raw in files.items()}
        with zipfile.ZipFile(target, 'x', zipfile.ZIP_DEFLATED) as z:
            for name, raw in files.items():
                z.writestr(name, raw)
            z.writestr('manifest.json', json.dumps(manifest, indent=2))

def restore(archive, destination):
    destination = Path(destination)
    if destination.exists():
        raise ValueError('Restore requires a new destination directory')
    with zipfile.ZipFile(archive) as z:
        manifest = json.loads(z.read('manifest.json'))
        files = {}
        for name, checksum in manifest.items():
            if name != 'trugvox.db' and not (name.startswith('media/') and len(Path(name).parts) == 2 and name.endswith('.wav')):
                raise ValueError('Invalid archive member')
            if '\\' in name or '..' in Path(name).parts or Path(name).is_absolute():
                raise ValueError('Unsafe archive path')
            raw = z.read(name)
            if hashlib.sha256(raw).hexdigest() != checksum:
                raise ValueError('Backup checksum mismatch')
            files[name] = raw
        if 'trugvox.db' not in files:
            raise ValueError('Database missing')
        destination.mkdir(parents=True)
        (destination / 'media').mkdir()
        for name, raw in files.items():
            (destination / name).write_bytes(raw)

if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('action', choices=['backup', 'restore'])
    p.add_argument('source')
    p.add_argument('destination')
    args = p.parse_args()
    (backup if args.action == 'backup' else restore)(args.source, args.destination)
