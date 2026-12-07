"""Convert pinned FTO and Megaminx upstream data to the App's asset formats."""

import argparse
from base64 import b64decode
import json
from pathlib import Path
import re
import zlib


DATA = Path(__file__).resolve().parents[1] / 'solver' / 'data'
FTO_STAGE_COUNT = 31
MINX_AXES = dict(zip(('U', 'L', 'F', 'R', 'BR', 'BL', 'DL', 'FL', 'FR', 'DR', 'B', 'D'), range(12)))
MINX_AMOUNTS = {'': 1, '2': 2, "2'": 3, "'": 4}


def build_fto(source):
    payload = re.search(r'SubgroupSizes [^`]+', source.read_text(encoding='utf-8'))[0]
    rows = [row.strip() for row in payload.splitlines() if row.startswith('Alg ')]
    sizes = tuple(map(int, payload.splitlines()[0].split()[1:]))
    if len(sizes) != FTO_STAGE_COUNT or len(rows) != sum(size - 1 for size in sizes):
        raise ValueError('Unexpected upstream FTO stage sizes')
    initial = rows[:sizes[0] - 1]
    # Whole-puzzle rotations are absent from the App's fixed-frame move set.
    first = [row for row in initial if 'T' not in row.split()]
    if len(first) != 11 or any('T' in row.split() for row in rows[len(initial):]):
        raise ValueError('Unexpected placement of FTO whole rotations')
    header = 'SubgroupSizes ' + ' '.join(map(str, (len(first) + 1, *sizes[1:])))
    (DATA / 'cubing_fto.sgs.txt').write_bytes(('\n'.join([header, *first, *rows[len(initial):]]) + '\n').encode('ascii'))


def build_megaminx(source):
    table = json.loads(source.read_bytes())
    lookups = b64decode(table['look1'], validate=True) + b64decode(table['look2'], validate=True)
    if len(lookups) != (77760 + 3600) * 2:
        raise ValueError('Unexpected Megaminx last-layer lookup sizes')
    words = bytearray()
    for formula in table['macros']:
        for token in reversed(formula.split()):
            name, suffix = re.fullmatch(r"([A-Z]+)(2?'?)", token).groups()
            words.append(MINX_AXES[name] * 5 + 5 - MINX_AMOUNTS[suffix])
        words.append(0)
    (DATA / 'neichen_megaminx_ll.bin').write_bytes(zlib.compress(b'MXLL1' + lookups + words, level=9))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--fto', type=Path)
    parser.add_argument('--megaminx', type=Path)
    args = parser.parse_args()
    if args.fto:
        build_fto(args.fto)
    if args.megaminx:
        build_megaminx(args.megaminx)


if __name__ == '__main__':
    main()
