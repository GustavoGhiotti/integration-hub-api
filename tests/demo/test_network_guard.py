import asyncio
import json
import smtplib
import socket

import pytest
import requests

from src.infrastructure.demo import http_fakes, network_guard
from src.infrastructure.demo.errors import DemoNetworkBlocked, DemoNotCovered
from src.infrastructure.demo.http_fakes import FakeRequest, FakeResponse, fake_http
from src.infrastructure.demo.outbox import write_outbox


@pytest.fixture
def guard():
    network_guard.install_network_guard()
    network_guard.install_network_guard()  # idempotente
    yield
    network_guard.uninstall_network_guard()


@pytest.fixture
def fakes():
    http_fakes.clear_fakes()
    http_fakes.install_http_fakes()
    yield
    http_fakes.uninstall_http_fakes()
    http_fakes.clear_fakes()


def test_socket_externo_bloqueado(guard):
    with pytest.raises(DemoNetworkBlocked):
        socket.create_connection(("example.com", 443))


def test_connect_e_connect_ex_bloqueados(guard):
    s = socket.socket()
    try:
        with pytest.raises(DemoNetworkBlocked):
            s.connect(("8.8.8.8", 53))
        with pytest.raises(DemoNetworkBlocked):
            s.connect_ex(("8.8.8.8", 53))
    finally:
        s.close()


def test_localhost_permitido(guard):
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)
    try:
        port = srv.getsockname()[1]
        cli = socket.create_connection(("127.0.0.1", port), timeout=2)
        cli.close()
        for host in ("localhost", "::1", "::ffff:127.0.0.1"):
            network_guard._check((host, port))  # nao levanta
    finally:
        srv.close()


def test_uninstall_restaura(guard):
    network_guard.uninstall_network_guard()
    assert not hasattr(socket.socket.connect, "_demo_guard")


def test_requests_vai_para_fake(fakes):
    @fake_http("GET", r"https://api\.exemplo/x")
    def _fake(req: FakeRequest) -> FakeResponse:
        assert req.params == {"a": "1"}
        return FakeResponse(200, json={"ok": True}, headers={"X-Demo": "1"})

    r = requests.get("https://api.exemplo/x", params={"a": "1"})
    assert r.status_code == 200
    assert r.json() == {"ok": True}
    assert r.headers["X-Demo"] == "1"


def test_requests_post_json_e_metodo_curinga(fakes):
    seen = {}

    @fake_http("*", r"https://api\.exemplo/y")
    def _fake(req: FakeRequest) -> FakeResponse:
        seen["req"] = req
        return FakeResponse(201, text="criado")

    r = requests.post("https://api.exemplo/y", json={"k": "v"})
    assert r.status_code == 201 and r.text == "criado"
    assert seen["req"].method == "POST"
    assert seen["req"].json == {"k": "v"}


def test_requests_post_form_vai_em_data(fakes):
    seen = {}

    @fake_http("post", r"/form$")
    def _fake(req: FakeRequest) -> FakeResponse:
        seen["req"] = req
        return FakeResponse(200)

    requests.post("https://api.exemplo/form", data={"a": "b"})
    assert seen["req"].json is None
    assert "a=b" in seen["req"].data


def test_requests_sem_fake_levanta_not_covered(fakes):
    with pytest.raises(DemoNotCovered) as exc:
        requests.get("https://nao.registrado/z")
    assert "GET" in str(exc.value) and "https://nao.registrado/z" in str(exc.value)


def test_smtplib_bloqueado(guard):
    with pytest.raises(DemoNetworkBlocked):
        smtplib.SMTP("smtp.gmail.com", 587)


def test_outbox_grava_json(tmp_path, monkeypatch):
    monkeypatch.setenv("DEMO_DIR", str(tmp_path))
    p1 = write_outbox("sms", {"msg": "olá"})
    p2 = write_outbox("sms", {"msg": "olá"})
    assert p1 != p2
    assert p1.parent == tmp_path / "outbox" / "sms"
    assert json.loads(p1.read_text(encoding="utf-8")) == {"msg": "olá"}
    assert "olá" in p1.read_text(encoding="utf-8")


def _server(kind=socket.SOCK_STREAM):
    srv = socket.socket(socket.AF_INET, kind)
    srv.bind(("127.0.0.1", 0))
    if kind == socket.SOCK_STREAM:
        srv.listen(1)
    return srv


def _chain(exc):
    """Percorre causa, contexto e subexcecoes de ExceptionGroup."""
    if exc is None:
        return
    yield exc
    for sub in getattr(exc, "exceptions", ()):
        yield from _chain(sub)
    yield from _chain(exc.__cause__ or exc.__context__)


def test_asyncio_open_connection_externo_bloqueado(guard):
    with pytest.raises(DemoNetworkBlocked):
        asyncio.run(asyncio.open_connection("127.0.0.2", 9))


def test_asyncio_open_connection_local_permitido(guard):
    srv = _server()
    port = srv.getsockname()[1]

    async def go():
        _, w = await asyncio.open_connection("127.0.0.1", port)
        w.close()

    try:
        asyncio.run(go())
    finally:
        srv.close()


def test_asyncio_sock_connect_bloqueado(guard):
    async def go():
        s = socket.socket()
        s.setblocking(False)
        try:
            await asyncio.get_running_loop().sock_connect(s, ("127.0.0.2", 9))
        finally:
            s.close()

    with pytest.raises(DemoNetworkBlocked):
        asyncio.run(go())


def test_asyncio_datagram_remoto_bloqueado(guard):
    async def go():
        await asyncio.get_running_loop().create_datagram_endpoint(
            asyncio.DatagramProtocol, remote_addr=("127.0.0.2", 9))

    with pytest.raises(DemoNetworkBlocked):
        asyncio.run(go())


def test_httpx_async_externo_bloqueado(guard):
    httpx = pytest.importorskip("httpx")

    async def go():
        async with httpx.AsyncClient(timeout=2) as c:
            await c.get("http://127.0.0.2:9/")

    with pytest.raises(Exception) as exc:
        asyncio.run(go())
    assert any(isinstance(e, DemoNetworkBlocked) for e in _chain(exc.value))


def test_getaddrinfo_externo_bloqueado_sem_lookup(monkeypatch):
    calls = []
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: calls.append(a) or [])
    monkeypatch.setattr(socket, "gethostbyname", lambda *a: calls.append(a) or "")
    monkeypatch.setattr(socket, "gethostbyname_ex", lambda *a: calls.append(a) or ("", [], []))
    network_guard.install_network_guard()
    try:
        with pytest.raises(DemoNetworkBlocked):
            socket.getaddrinfo("exemplo.invalid", 80)
        with pytest.raises(DemoNetworkBlocked):
            socket.gethostbyname("exemplo.invalid")
        with pytest.raises(DemoNetworkBlocked):
            socket.gethostbyname_ex("exemplo.invalid")
        assert calls == []
        socket.getaddrinfo("localhost", 80)  # liberado: chega no original
        assert len(calls) == 1
    finally:
        network_guard.uninstall_network_guard()


def test_getaddrinfo_localhost_funciona(guard):
    assert socket.getaddrinfo("localhost", 80)
    assert socket.gethostbyname("127.0.0.1") == "127.0.0.1"


def test_udp_sendto_externo_bloqueado_e_local_permitido(guard):
    srv = _server(socket.SOCK_DGRAM)
    cli = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        with pytest.raises(DemoNetworkBlocked):
            cli.sendto(b"x", ("127.0.0.2", 9))
        with pytest.raises(DemoNetworkBlocked):
            cli.sendto(b"x", 0, ("127.0.0.2", 9))
        if hasattr(cli, "sendmsg"):
            with pytest.raises(DemoNetworkBlocked):
                cli.sendmsg([b"x"], [], 0, ("127.0.0.2", 9))
        cli.sendto(b"ok", srv.getsockname())
        srv.settimeout(2)
        assert srv.recvfrom(10)[0] == b"ok"
    finally:
        cli.close()
        srv.close()


def _snapshot():
    return (socket.socket.connect, socket.socket.connect_ex, socket.socket.sendto,
            getattr(socket.socket, "sendmsg", None), socket.getaddrinfo,
            socket.gethostbyname, socket.gethostbyname_ex, socket.create_connection,
            asyncio.base_events.BaseEventLoop.create_connection,
            asyncio.base_events.BaseEventLoop.create_datagram_endpoint,
            asyncio.base_events.BaseEventLoop.sock_connect)


def test_uninstall_restaura_tudo():
    before = _snapshot()
    network_guard.install_network_guard()
    network_guard.uninstall_network_guard()
    assert before == _snapshot()


def _recv_probe(host="127.0.0.2"):
    rcv = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        rcv.bind((host, 0))
    except OSError:
        rcv.close()
        pytest.skip(f"{host} indisponivel")
    rcv.settimeout(0.3)
    return rcv


def _nothing_received(rcv):
    try:
        rcv.recvfrom(10)
    except socket.timeout:
        return True
    return False


def test_asyncio_transport_sendto_externo_bloqueado(guard):
    rcv = _recv_probe()
    port = rcv.getsockname()[1]

    async def go():
        t, _ = await asyncio.get_running_loop().create_datagram_endpoint(
            asyncio.DatagramProtocol, local_addr=("127.0.0.1", 0))
        try:
            t.sendto(b"x", ("127.0.0.2", port))
            await asyncio.sleep(0.2)
        finally:
            t.close()

    try:
        with pytest.raises(DemoNetworkBlocked):
            asyncio.run(go())
        assert _nothing_received(rcv)
    finally:
        rcv.close()


def test_asyncio_sock_sendto_externo_bloqueado(guard):
    rcv = _recv_probe()
    port = rcv.getsockname()[1]

    async def go():
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.bind(("127.0.0.1", 0))
        s.setblocking(False)
        try:
            await asyncio.get_running_loop().sock_sendto(s, b"x", ("127.0.0.2", port))
        finally:
            s.close()

    try:
        with pytest.raises(DemoNetworkBlocked):
            asyncio.run(go())
        assert _nothing_received(rcv)
    finally:
        rcv.close()


def test_asyncio_udp_local_permitido(guard):
    rcv = _recv_probe("127.0.0.1")
    rcv.settimeout(2)
    port = rcv.getsockname()[1]

    async def go():
        t, _ = await asyncio.get_running_loop().create_datagram_endpoint(
            asyncio.DatagramProtocol, local_addr=("127.0.0.1", 0))
        t.sendto(b"ok", ("127.0.0.1", port))
        await asyncio.sleep(0.2)
        t.close()

    try:
        asyncio.run(go())
        assert rcv.recvfrom(10)[0] == b"ok"
    finally:
        rcv.close()
