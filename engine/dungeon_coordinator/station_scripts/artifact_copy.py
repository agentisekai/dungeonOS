"""Copy explicitly paired artifacts byte-for-byte; independent gates decide acceptance."""
from pathlib import Path, PurePosixPath
import json


def safe_path(value):
    path = PurePosixPath(value)
    if path.is_absolute() or '..' in path.parts or not path.parts or '\\' in value:
        raise ValueError('Unsafe copy path')
    return path


def main():
    incoming = Path('/room/in')
    contract = json.loads((incoming / 'station/contract.json').read_text())
    inputs, outputs = contract.get('inputs'), contract.get('outputs')
    if contract.get('station_id') != 'artifact-copy' or not isinstance(inputs, list) or not isinstance(outputs, list) or not 1 <= len(inputs) == len(outputs) <= 4:
        raise ValueError('Artifact copy requires one to four explicitly paired inputs and outputs')
    for source, destination in zip(inputs, outputs):
        safe_path(source)
        safe_path(destination)
        if not destination.startswith('out/'):
            raise ValueError('Copy outputs must be declared under out/')
        raw = (incoming / source).read_bytes()
        if len(raw) > 1024 * 1024:
            raise ValueError('Artifact exceeds copy budget')
        target = Path('/room/out') / destination
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open('xb') as stream:
            stream.write(raw)


if __name__ == '__main__':
    main()
