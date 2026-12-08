# KIT — copiar como está
"""Guarda de rede do modo demo: so loopback e permitido (somente stdlib)."""
import asyncio.base_events
import asyncio.proactor_events
import asyncio.selector_events
import socket
import sys

from .errors import DemoNetworkBlocked

_ALLOWED = {"127.0.0.1", "::1", "localhost", "::ffff:127.0.0.1"}
_patched: list = []  # (objeto, nome, original)


def _host_of(address):
    if isinstance(address, (tuple, list)) and address:
        host = address[0]
        if isinstance(host, bytes):
            host = host.decode("ascii", "ignore")
        return None if host is None else str(host)
    return None  # AF_UNIX etc.: nao e rede


def _check_host(host) -> None:
    if host is None:
        return
    if isinstance(host, bytes):
        host = host.decode("ascii", "ignore")
    if str(host).strip().lower() not in _ALLOWED:
        raise DemoNetworkBlocked(host)


def _check(address) -> None:
    _check_host(_host_of(address))


def _patch(obj, name, make_wrapper) -> None:
    original = getattr(obj, name, None)
    if original is None:
        return
    wrapper = make_wrapper(original)
    wrapper._demo_guard = True
    _patched.append((obj, name, original))
    setattr(obj, name, wrapper)


def _connect(orig):
    def wrapper(self, address, *args, **kwargs):
        _check(address)
        return orig(self, address, *args, **kwargs)
    return wrapper


def _sendto(orig):
    def wrapper(self, data, *args, **kwargs):
        # sendto(data, addr) ou sendto(data, flags, addr)
        if args:
            _check(args[-1])
        return orig(self, data, *args, **kwargs)
    return wrapper


def _sendmsg(orig):
    def wrapper(self, buffers, *args, **kwargs):
        # sendmsg(buffers[, ancdata[, flags[, address]]])
        _check(args[2] if len(args) > 2 else kwargs.get("address"))
        return orig(self, buffers, *args, **kwargs)
    return wrapper


def _host_func(orig):
    def wrapper(host, *args, **kwargs):
        _check_host(host)
        return orig(host, *args, **kwargs)
    return wrapper


def _create_connection(orig):
    def wrapper(address, *args, **kwargs):
        _check(address)
        return orig(address, *args, **kwargs)
    return wrapper


def _loop_create_connection(orig):
    async def wrapper(self, protocol_factory, host=None, port=None, *args, **kwargs):
        _check_host(host)
        return await orig(self, protocol_factory, host, port, *args, **kwargs)
    return wrapper


def _loop_datagram(orig):
    async def wrapper(self, protocol_factory, local_addr=None, remote_addr=None,
                      *args, **kwargs):
        _check(local_addr)
        _check(remote_addr)
        return await orig(self, protocol_factory, local_addr, remote_addr,
                          *args, **kwargs)
    return wrapper


def _loop_sock_connect(orig):
    async def wrapper(self, sock, address):
        _check(address)
        return await orig(self, sock, address)
    return wrapper


def _transport_sendto(orig):
    def wrapper(self, data, addr=None):
        _check(addr)
        return orig(self, data, addr)
    return wrapper


def _loop_sock_sendto(orig):
    async def wrapper(self, sock, data, address):
        _check(address)
        return await orig(self, sock, data, address)
    return wrapper


def _proactor_addr(orig):
    # IocpProactor.sendto(conn, buf, flags=0, addr=None) / connect(conn, address)
    def wrapper(self, conn, *args, **kwargs):
        _check(kwargs.get("addr", kwargs.get("address")) if kwargs
               else (args[-1] if args else None))
        return orig(self, conn, *args, **kwargs)
    return wrapper


def install_network_guard() -> None:
    if _patched:
        return
    s = socket.socket
    _patch(s, "connect", _connect)
    _patch(s, "connect_ex", _connect)
    _patch(s, "sendto", _sendto)
    _patch(s, "sendmsg", _sendmsg)
    _patch(socket, "create_connection", _create_connection)
    for name in ("getaddrinfo", "gethostbyname", "gethostbyname_ex"):
        _patch(socket, name, _host_func)
    base = asyncio.base_events.BaseEventLoop
    _patch(base, "create_connection", _loop_create_connection)
    _patch(base, "create_datagram_endpoint", _loop_datagram)
    for cls in (base, asyncio.selector_events.BaseSelectorEventLoop,
                getattr(asyncio.proactor_events, "BaseProactorEventLoop", None)):
        if cls is not None and "sock_connect" in vars(cls):
            _patch(cls, "sock_connect", _loop_sock_connect)
    for cls in (base, asyncio.selector_events.BaseSelectorEventLoop,
                getattr(asyncio.proactor_events, "BaseProactorEventLoop", None)):
        if cls is not None and "sock_sendto" in vars(cls):
            _patch(cls, "sock_sendto", _loop_sock_sendto)
    for cls in (getattr(asyncio.selector_events, "_SelectorDatagramTransport", None),
                getattr(asyncio.proactor_events, "_ProactorDatagramTransport", None)):
        if cls is not None and "sendto" in vars(cls):
            _patch(cls, "sendto", _transport_sendto)
    if sys.platform == "win32":
        from asyncio import windows_events
        _patch(windows_events.IocpProactor, "sendto", _proactor_addr)
        _patch(windows_events.IocpProactor, "connect", _proactor_addr)


def uninstall_network_guard() -> None:
    while _patched:
        obj, name, original = _patched.pop()
        setattr(obj, name, original)
