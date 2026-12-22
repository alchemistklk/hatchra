"""Forward local TCP connections through exec into a networkless container."""
import asyncio
from contextlib import contextmanager
import socket
import subprocess
import threading


_LIMIT = 16
# Carry each TCP FIN independently of Docker exec's stream lifetime.
# Both directions use a two-byte frame length with zero for FIN.
_GUEST = """
import os, socket, sys, threading

with socket.create_connection(("127.0.0.1", int(sys.argv[1])), timeout=5) as service:
    service.settimeout(None)

    def upload():
        try:
            while size := int.from_bytes(sys.stdin.buffer.read(2), "big"):
                data = sys.stdin.buffer.read(size)
                if len(data) != size:
                    os._exit(1)
                service.sendall(data)
            service.shutdown(socket.SHUT_WR)
        except OSError:
            os._exit(1)

    sender = threading.Thread(target=upload, daemon=True)
    sender.start()
    while True:
        data = service.recv(65535)
        sys.stdout.buffer.write(len(data).to_bytes(2, "big") + data)
        sys.stdout.buffer.flush()
        if not data:
            break
    sender.join()
"""


async def _upload(client, channel):
    loop = asyncio.get_running_loop()
    while True:
        data = await loop.sock_recv(client, 65535)
        channel.write(len(data).to_bytes(2, "big") + data)
        await channel.drain()
        if not data:
            channel.write_eof()
            break


async def _download(reader, client):
    loop = asyncio.get_running_loop()
    while size := int.from_bytes(await reader.readexactly(2), "big"):
        await loop.sock_sendall(client, await reader.readexactly(size))
    client.shutdown(socket.SHUT_WR)
    # Wait for the guest to finish draining any remaining upload.
    await reader.read(1)


async def _forward(client, command):
    with client:
        try:
            with _channel(command) as sock:
                await _exchange(client, sock)
        except OSError:
            # A refused connection or failed exec affects only this client.
            pass


async def _exchange(client, sock):
    reader, writer = await asyncio.open_connection(sock=sock)
    try:
        async with asyncio.TaskGroup() as group:
            group.create_task(_upload(client, writer))
            group.create_task(_download(reader, client))
    except* (OSError, asyncio.IncompleteReadError):
        pass
    finally:
        writer.transport.abort()
        await writer.wait_closed()


@contextmanager
def _channel(command):
    local, child = socket.socketpair()
    with local, child, subprocess.Popen(
        command, stdin=child, stdout=child, stderr=subprocess.DEVNULL,
    ) as process:
        child.close()
        try:
            yield local
        finally:
            if process.poll() is None:
                process.kill()


async def _serve(listener, command, stop):
    loop = asyncio.get_running_loop()
    active = set()
    while not stop.is_set():
        try:
            client, _ = await asyncio.wait_for(loop.sock_accept(listener), 0.1)
        except TimeoutError:
            continue
        if len(active) >= _LIMIT:
            client.close()
            continue
        task = asyncio.create_task(_forward(client, command))
        active.add(task)
        task.add_done_callback(active.discard)
    # asyncio.run cancels and joins all outstanding connections on return.


@contextmanager
def relay(docker, cid, host, guest):
    """Bind synchronously, deferring exec until each connection arrives."""
    command = [*docker, "exec", "-i", cid, "python3", "-I", "-S", "-c", _GUEST, str(guest)]
    with socket.create_server(("127.0.0.1", host), backlog=_LIMIT) as listener:
        listener.setblocking(False)
        stop = threading.Event()
        worker = threading.Thread(target=asyncio.run, args=(_serve(listener, command, stop),))
        worker.start()
        try:
            yield listener.getsockname()[1]
        finally:
            stop.set()
            worker.join()
