#!/usr/bin/env python3
"""A plain TCP forward for a model link: model_link.py --listen 127.0.0.1:<port> --to <host>:<port>

The engine only talks to 127.0.0.1. When the model server is on another approved machine of a private network
that already authenticates machines (a tailnet), this carries the bytes there. It listens on loopback only and
refuses any other listen address. For anything else use the ssh kind of link. Standard library only."""
import argparse
import asyncio


async def pipe(reader, writer):
    try:
        while data := await reader.read(65536):
            writer.write(data)
            await writer.drain()
    except (ConnectionError, asyncio.CancelledError):
        pass
    finally:
        writer.close()


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--listen', required=True)
    parser.add_argument('--to', required=True)
    args = parser.parse_args()
    host, port = args.listen.rsplit(':', 1)
    if host not in ('127.0.0.1', '::1', 'localhost'):
        raise SystemExit('a model link listens on this machine only')
    far_host, far_port = args.to.rsplit(':', 1)

    async def handle(reader, writer):
        try:
            far_reader, far_writer = await asyncio.wait_for(asyncio.open_connection(far_host, int(far_port)), 10)
        except (OSError, asyncio.TimeoutError):
            writer.close()
            return
        await asyncio.gather(pipe(reader, far_writer), pipe(far_reader, writer))

    server = await asyncio.start_server(handle, host, int(port))
    async with server:
        await server.serve_forever()


if __name__ == '__main__':
    asyncio.run(main())
