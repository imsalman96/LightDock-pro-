"""TCP Client, TCP Server (unlimited multi-client or single-client), PROXY, and UDP Peer/Server channels."""

from __future__ import annotations

import socket
import threading
from typing import List, Optional, Tuple

from .base import BaseChannel, ChannelStatus


def _resolve_host(host: str) -> str:
    h = host.strip()
    if h.upper() == "LOCALHOST":
        return "127.0.0.1"
    return h


class TcpClientChannel(BaseChannel):
    def __init__(self, channel_no: int, host: str, port: int, **kwargs) -> None:
        super().__init__(channel_no, f"{host}:{port}", **kwargs)
        self.host = _resolve_host(host)
        self.port = port
        self._sock: Optional[socket.socket] = None
        self._lock = threading.Lock()

    def open(self) -> bool:
        self._stop_event.clear()
        self._set_status(ChannelStatus.WAITING)
        self._thread = threading.Thread(target=self._connect_and_read, daemon=True)
        self._thread.start()
        return True

    def _connect_and_read(self) -> None:
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.settimeout(3.0)
            sock.connect((self.host, self.port))
            sock.settimeout(0.1)
            self._sock = sock
            self._set_status(ChannelStatus.OPEN)
        except Exception as exc:
            if not self._stop_event.is_set():
                self._set_status(ChannelStatus.ERROR)
                self._emit_error(f"Error on channel {self.setting_str}: {exc}")
            return

        while not self._stop_event.is_set():
            try:
                data = self._sock.recv(8192)
                if not data:
                    if not self._stop_event.is_set():
                        self._emit_error(f"Error on channel {self.setting_str}: TCP/IP connection closed by the remote computer")
                        self._set_status(ChannelStatus.CLOSED)
                    break
                self._emit_data(data)
            except socket.timeout:
                continue
            except OSError:
                break

    def write(self, data: bytes) -> bool:
        if not self._sock or self.status != ChannelStatus.OPEN:
            return False
        with self._lock:
            try:
                self._sock.sendall(data)
                return True
            except Exception as exc:
                self._emit_error(f"TCP write error on {self.setting_str}: {exc}")
                return False

    def close(self) -> None:
        self._stop_event.set()
        if self._sock:
            try:
                self._sock.close()
            except Exception:
                pass
            self._sock = None
        super().close()


class TcpServerChannel(BaseChannel):
    def __init__(
        self,
        channel_no: int,
        port: int,
        unlimited_clients: bool = True,
        is_proxy: bool = False,
        **kwargs,
    ) -> None:
        prefix = "PROXY" if is_proxy else "SERVER"
        super().__init__(channel_no, f"{prefix}:{port}", **kwargs)
        self.port = port
        self.unlimited_clients = unlimited_clients
        self.is_proxy = is_proxy
        self._srv: Optional[socket.socket] = None
        self._clients: List[socket.socket] = []
        self._lock = threading.Lock()

    def open(self) -> bool:
        self._stop_event.clear()
        try:
            srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            srv.bind(("0.0.0.0", self.port))
            srv.listen(16 if self.unlimited_clients else 1)
            srv.settimeout(0.2)
            self._srv = srv
            self._set_status(ChannelStatus.WAITING)
            self._thread = threading.Thread(target=self._accept_loop, daemon=True)
            self._thread.start()
            return True
        except Exception as exc:
            self._set_status(ChannelStatus.ERROR)
            self._emit_error(f"IP Address / TCP port in use ({self.port}): {exc}")
            return False

    def _accept_loop(self) -> None:
        while not self._stop_event.is_set() and self._srv:
            try:
                client, _ = self._srv.accept()
            except socket.timeout:
                continue
            except OSError:
                break

            with self._lock:
                if not self.unlimited_clients and len(self._clients) >= 1:
                    try:
                        client.close()
                    except Exception:
                        pass
                    continue
                client.settimeout(0.1)
                self._clients.append(client)
                self._set_status(ChannelStatus.OPEN)
            threading.Thread(target=self._client_loop, args=(client,), daemon=True).start()

    def _client_loop(self, client: socket.socket) -> None:
        while not self._stop_event.is_set():
            try:
                data = client.recv(8192)
                if not data:
                    break
                self._emit_data(data)
            except socket.timeout:
                continue
            except OSError:
                break
        with self._lock:
            if client in self._clients:
                self._clients.remove(client)
            try:
                client.close()
            except Exception:
                pass
            if not self._clients and not self._stop_event.is_set():
                self._set_status(ChannelStatus.WAITING)

    def drop_clients(self) -> None:
        with self._lock:
            for c in self._clients:
                try:
                    c.close()
                except Exception:
                    pass
            self._clients.clear()
            if not self._stop_event.is_set():
                self._set_status(ChannelStatus.WAITING)

    def write(self, data: bytes) -> bool:
        with self._lock:
            if not self._clients:
                return False
            ok = False
            dead: List[socket.socket] = []
            for c in self._clients:
                try:
                    c.sendall(data)
                    ok = True
                except Exception:
                    dead.append(c)
            for c in dead:
                self._clients.remove(c)
            return ok

    def close(self) -> None:
        self._stop_event.set()
        self.drop_clients()
        if self._srv:
            try:
                self._srv.close()
            except Exception:
                pass
            self._srv = None
        super().close()


class UdpChannel(BaseChannel):
    """Supports UDP:RemoteHost:Port, UDP:RemoteHost:RemotePort:LocalPort, and UDP:LocalPort."""

    def __init__(
        self,
        channel_no: int,
        setting_str: str,
        remote_host: Optional[str],
        remote_port: Optional[int],
        local_port: int,
        **kwargs,
    ) -> None:
        super().__init__(channel_no, setting_str, **kwargs)
        self.remote_host = _resolve_host(remote_host) if remote_host else None
        self.remote_port = remote_port
        self.local_port = local_port
        self._last_peer: Optional[Tuple[str, int]] = (
            (self.remote_host, self.remote_port) if (self.remote_host and self.remote_port) else None
        )
        self._sock: Optional[socket.socket] = None
        self._lock = threading.Lock()

    def open(self) -> bool:
        self._stop_event.clear()
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind(("0.0.0.0", self.local_port))
            sock.settimeout(0.1)
            self._sock = sock
            self._set_status(ChannelStatus.OPEN)
            self._thread = threading.Thread(target=self._recv_loop, daemon=True)
            self._thread.start()
            return True
        except Exception as exc:
            self._set_status(ChannelStatus.ERROR)
            self._emit_error(f"UDP bind error on port {self.local_port}: {exc}")
            return False

    def _recv_loop(self) -> None:
        while not self._stop_event.is_set() and self._sock:
            try:
                data, addr = self._sock.recvfrom(65535)
                if self.remote_host is None:
                    self._last_peer = addr
                if data:
                    self._emit_data(data)
            except socket.timeout:
                continue
            except OSError:
                break

    def write(self, data: bytes) -> bool:
        if not self._sock or self.status != ChannelStatus.OPEN:
            return False
        target = (
            (self.remote_host, self.remote_port)
            if (self.remote_host and self.remote_port)
            else self._last_peer
        )
        if not target:
            return False
        with self._lock:
            try:
                self._sock.sendto(data, target)
                return True
            except Exception as exc:
                self._emit_error(f"UDP send error: {exc}")
                return False

    def close(self) -> None:
        self._stop_event.set()
        if self._sock:
            try:
                self._sock.close()
            except Exception:
                pass
            self._sock = None
        super().close()
