#!/usr/bin/env python3
"""Independent selected-locate or whole-market ITCH order-state oracle.

Uses Python's binary input and dictionary rather than GIG framing, decode or
book code. Reads from standard input and emits only a bounded aggregate receipt.
"""
import argparse
import hashlib
import json
import sys

MAX_BYTES = 12 * 1024**3
MAX_RECORDS = 400_000_000
MAX_ORDERS = 500_000
MAX_MARKET_ORDERS = 8_000_000
LENGTHS = {b'R':39,b'A':36,b'F':40,b'E':31,b'C':36,b'X':23,b'D':19,b'U':35}


def replay(stream, expected, locate, boundary=None):
    source = hashlib.sha256()
    orders = {}
    directories = {}
    order_cap = MAX_ORDERS if locate else MAX_MARKET_ORDERS
    frames = size = mutations = 0
    started = ended = False
    while prefix := stream.read(2):
        if len(prefix) != 2:
            raise ValueError('truncated frame length')
        length = int.from_bytes(prefix,'big')
        size += length + 2
        if size > MAX_BYTES or length and frames == MAX_RECORDS:
            raise ValueError('source budget')
        source.update(prefix)
        if length == 0:
            if stream.read(1):
                raise ValueError('bytes after terminator')
            break
        row = stream.read(length)
        if len(row) != length or length < 3 or ended:
            raise ValueError('frame boundary')
        ordinal = frames
        frames += 1
        source.update(row)
        kind = row[:1]
        if kind == b'S':
            if length != 12 or row[1:3] != b'\0\0' or row[11:] not in (b'O',b'S',b'Q',b'M',b'E',b'C'):
                raise ValueError('system event')
            if row[11:] == b'O':
                if ordinal:
                    raise ValueError('unexpected start')
                started = True
            elif not started:
                raise ValueError('missing source start')
            ended = row[11:] == b'C'
            continue
        frame_locate = int.from_bytes(row[1:3], 'big')
        if (boundary is not None and frames > boundary or
                (locate and frame_locate != locate) or kind not in LENGTHS):
            continue
        if not started or length != LENGTHS[kind]:
            raise ValueError('selected frame contract')
        if kind == b'R':
            if not frame_locate or frame_locate in directories:
                raise ValueError('duplicate directory')
            directories[frame_locate] = row[11:19]
            continue
        stock = directories.get(frame_locate)
        if stock is None:
            raise ValueError('selected directory unavailable')
        reference = int.from_bytes(row[11:19],'big')
        if not reference:
            raise ValueError('zero reference')
        if kind in (b'A',b'F'):
            side = row[19:20]
            shares = int.from_bytes(row[20:24],'big')
            price = int.from_bytes(row[32:36],'big')
            if (len(orders) == order_cap or reference in orders or
                    side not in (b'B',b'S') or not shares or not price or row[24:32] != stock):
                raise ValueError('selected add rejected')
            orders[reference] = (side,price,shares,ordinal,frame_locate)
        elif reference not in orders or orders[reference][4] != frame_locate:
            raise ValueError('unknown live order')
        elif kind == b'D':
            del orders[reference]
        elif kind == b'U':
            replacement = int.from_bytes(row[19:27],'big')
            shares = int.from_bytes(row[27:31],'big')
            price = int.from_bytes(row[31:35],'big')
            if not replacement or replacement in orders or not shares or not price:
                raise ValueError('selected replacement rejected')
            side = orders.pop(reference)[0]
            orders[replacement] = (side,price,shares,ordinal,frame_locate)
        else:
            size_delta = int.from_bytes(row[19:23],'big')
            side,price,shares,priority,order_locate = orders[reference]
            if not 0 < size_delta <= shares:
                raise ValueError('selected reduction rejected')
            if size_delta == shares:
                del orders[reference]
            else:
                orders[reference] = (side,price,shares-size_delta,priority,order_locate)
        mutations += 1
    if not ended or not directories or boundary is not None and boundary > frames or source.hexdigest() != expected:
        raise ValueError('source pin or requested boundary')
    state = hashlib.sha256()
    for reference in sorted(orders):
        side,price,shares,priority,order_locate = orders[reference]
        if not locate:
            state.update(b'%d,' % order_locate)
        state.update(b'%d,%s,%d,%d,%d\n' % (reference,side,price,shares,priority))
    result = dict(decoded_sha256=expected, active_orders=len(orders), mutations=mutations,
                  order_state_sha256=state.hexdigest(), exchange_certified=False)
    point = frames if boundary is None else boundary
    if locate:
        return dict(result, selected_book_frame_count=point, stock_locate=locate)
    return dict(result, market_book_frame_count=point, scope='ALL_SUPPLIED_LOCATES',
                directory_count=len(directories))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('decoded_sha256')
    parser.add_argument('locate', type=int, help='stock locate, or 0 for all supplied locates')
    parser.add_argument('frame_count', type=int, nargs='?')
    args = parser.parse_args()
    if (len(args.decoded_sha256) != 64 or any(c not in '0123456789abcdef' for c in args.decoded_sha256)
            or not 0 <= args.locate <= 65535
            or args.frame_count is not None and not 1 <= args.frame_count <= MAX_RECORDS):
        parser.error('invalid decoded pin, locate or frame count')
    try:
        result = replay(sys.stdin.buffer,args.decoded_sha256,args.locate,args.frame_count)
    except (ValueError,OSError,MemoryError):
        parser.exit(1,'Independent order-state replay refused.\n')
    print(json.dumps(result,sort_keys=True))


if __name__ == '__main__':
    main()
