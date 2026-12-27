#!/usr/bin/env python3
"""PC Power Controller - Web UI & Wake-on-LAN / Agent Relay Server.

Python 3 standard library only (no pip install required).
"""
from __future__ import annotations

import argparse
import hmac
import json
import mimetypes
import os
import platform
import re
import socket
import subprocess
import threading
import urllib.error
import urllib.request
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"

MAC_RE = re.compile(r"^[0-9A-Fa-f]{2}([:-]?[0-9A-Fa-f]{2}){5}$")


def normalize_mac(mac: str) -> str:
    raw = mac.strip()
    if not MAC_RE.match(raw):
        raise ValueError("MACアドレスの形式が正しくありません（例: AA:BB:CC:DD:EE:FF）")
    hex_only = raw.replace(":", "").replace("-", "").upper()
    if len(hex_only) != 12:
        raise ValueError("MACアドレスは12桁の16進数で指定してください")
    return ":".join(hex_only[i : i + 2] for i in range(0, 12, 2))


def build_wol_packet(mac: str) -> bytes:
    """Build a 102-byte Wake-on-LAN magic packet."""
    norm = normalize_mac(mac)
    mac_bytes = bytes.fromhex(norm.replace(":", ""))
    return b"\xff" * 6 + mac_bytes * 16


def send_wol(mac: str, broadcast: str = "255.255.255.255", port: int = 9) -> str:
    packet = build_wol_packet(mac)
    target_ip = (broadcast or "255.255.255.255").strip()
    target_port = int(port or 9)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        sock.sendto(packet, (target_ip, target_port))
    return f"WoLマジックパケットを送信しました（{target_ip}:{target_port} / {len(packet)} bytes）"


def list_local_ipv4_addresses() -> list[str]:
    ips: list[str] = []
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            primary = s.getsockname()[0]
            if primary and primary not in ips:
                ips.append(primary)
    except OSError:
        pass
    try:
        hostname = socket.gethostname()
        for info in socket.getaddrinfo(hostname, None, socket.AF_INET):
            addr = info[4][0]
            if addr and not addr.startswith("127.") and addr not in ips:
                ips.append(addr)
    except OSError:
        pass
    return ips or ["127.0.0.1"]


def _ping_host(ip: str, timeout_sec: float = 1.0) -> bool:
    if not ip:
        return False
    system = platform.system().lower()
    if system == "windows":
        cmd = ["ping", "-n", "1", "-w", str(max(200, int(timeout_sec * 1000))), ip]
    elif system == "darwin":
        cmd = ["ping", "-c", "1", "-W", str(max(200, int(timeout_sec * 1000))), ip]
    else:
        cmd = ["ping", "-c", "1", "-W", str(max(1, int(round(timeout_sec)))), ip]
    try:
        res = subprocess.run(
            cmd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=timeout_sec + 1.5,
            check=False,
        )
        return res.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def _tcp_probe(ip: str, port: int, timeout_sec: float = 1.0) -> bool:
    if not ip or not port:
        return False
    try:
        with socket.create_connection((ip, int(port)), timeout=timeout_sec):
            return True
    except OSError:
        return False


def check_agent_health(pc: dict[str, Any], timeout_sec: float = 1.5) -> tuple[bool, dict[str, Any] | None, str]:
    ip = (pc.get("ip") or "").strip()
    agent_port = int(pc.get("agent_port") or 0)
    if not ip or agent_port <= 0:
        return False, None, "エージェント未設定"
    url = f"http://{ip}:{agent_port}/health"
    req = urllib.request.Request(url, method="GET")
    token = (pc.get("agent_token") or "").strip()
    if token:
        req.add_header("Authorization", f"Bearer {token}")
        req.add_header("X-Agent-Token", token)
    try:
        with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
            if 200 <= resp.status < 300:
                body = json.loads(resp.read().decode("utf-8", errors="replace") or "{}")
                return True, body, "エージェント応答あり"
            return False, None, f"HTTP {resp.status}"
    except urllib.error.HTTPError as exc:
        return False, None, f"エージェント HTTP {exc.code}"
    except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
        return False, None, str(exc)


def check_pc_status(pc: dict[str, Any]) -> dict[str, Any]:
    ip = (pc.get("ip") or "").strip()
    agent_port = int(pc.get("agent_port") or 0)
    if not ip:
        return {
            "online": False,
            "method": "none",
            "agent_ok": False,
            "detail": "IPアドレス未設定",
        }
    if agent_port > 0:
        agent_ok, info, detail = check_agent_health(pc)
        if agent_ok:
            dry = "（テストモード）" if info and info.get("dry_run") else ""
            host = info.get("hostname", "") if info else ""
            msg = f"エージェント稼働中{dry}"
            if host:
                msg = f"{host} / {msg}"
            return {
                "online": True,
                "method": "agent",
                "agent_ok": True,
                "detail": msg,
            }
        if _tcp_probe(ip, agent_port, timeout_sec=0.8):
            return {
                "online": True,
                "method": "tcp",
                "agent_ok": False,
                "detail": f"TCP応答あり（{detail}）",
            }
    if _ping_host(ip, timeout_sec=1.0):
        return {
            "online": True,
            "method": "ping",
            "agent_ok": False,
            "detail": "ping応答あり（エージェント未接続）",
        }
    return {
        "online": False,
        "method": "ping",
        "agent_ok": False,
        "detail": "応答なし（オフライン）",
    }


def call_agent(pc: dict[str, Any], action: str, timeout_sec: float = 5.0) -> tuple[bool, str, dict[str, Any] | None]:
    if action not in ("reboot", "shutdown"):
        return False, "未対応の操作です", None
    ip = (pc.get("ip") or "").strip()
    agent_port = int(pc.get("agent_port") or 0)
    token = (pc.get("agent_token") or "").strip()
    if not ip:
        return False, "PCのIPアドレスが設定されていません", None
    if agent_port <= 0:
        return False, "エージェントのポートが設定されていません", None
    url = f"http://{ip}:{agent_port}/{action}"
    req = urllib.request.Request(url, data=b"{}", method="POST")
    req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("Authorization", f"Bearer {token}")
        req.add_header("X-Agent-Token", token)
    try:
        with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
            raw = resp.read().decode("utf-8", errors="replace") or "{}"
            payload = json.loads(raw)
            msg = payload.get("message") or ("再起動を要求しました" if action == "reboot" else "シャットダウンを要求しました")
            return True, msg, payload
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        try:
            err_msg = json.loads(body).get("error") or f"HTTP {exc.code}"
        except json.JSONDecodeError:
            err_msg = f"HTTP {exc.code}"
        if exc.code == 401:
            err_msg = "エージェントのトークンが一致しません（401）"
        return False, err_msg, None
    except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
        return False, f"エージェントに接続できませんでした: {exc}", None


class ConfigStore:
    def __init__(self, path: Path) -> None:
        self.path = path
        self._lock = threading.Lock()
        self._data: dict[str, Any] = {"pcs": []}
        self._load()

    def _load(self) -> None:
        if not self.path.exists():
            return
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(raw, dict) and isinstance(raw.get("pcs"), list):
                self._data = raw
        except (OSError, json.JSONDecodeError):
            self._data = {"pcs": []}

    def _save_locked(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self._data, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, self.path)

    @staticmethod
    def _public_pc(pc: dict[str, Any]) -> dict[str, Any]:
        return {
            "id": pc["id"],
            "name": pc.get("name", ""),
            "mac": pc.get("mac", ""),
            "ip": pc.get("ip", ""),
            "broadcast": pc.get("broadcast", "255.255.255.255"),
            "wol_port": int(pc.get("wol_port") or 9),
            "agent_port": int(pc.get("agent_port") or 8765),
            "has_agent_token": bool((pc.get("agent_token") or "").strip()),
        }

    def list_public(self) -> list[dict[str, Any]]:
        with self._lock:
            return [self._public_pc(pc) for pc in self._data["pcs"]]

    def get_internal(self, pc_id: str) -> dict[str, Any] | None:
        with self._lock:
            for pc in self._data["pcs"]:
                if pc.get("id") == pc_id:
                    return dict(pc)
        return None

    def add_pc(self, payload: dict[str, Any]) -> dict[str, Any]:
        name = str(payload.get("name") or "").strip()
        if not name:
            raise ValueError("PC名を入力してください")
        mac = normalize_mac(str(payload.get("mac") or ""))
        ip = str(payload.get("ip") or "").strip()
        broadcast = str(payload.get("broadcast") or "255.255.255.255").strip() or "255.255.255.255"
        wol_port = int(payload.get("wol_port") or 9)
        if not (1 <= wol_port <= 65535):
            raise ValueError("WoLポートは1〜65535で指定してください")
        agent_port = int(payload.get("agent_port") or 8765)
        if not (0 <= agent_port <= 65535):
            raise ValueError("エージェントポートは0〜65535で指定してください")
        agent_token = str(payload.get("agent_token") or "").strip()
        pc = {
            "id": uuid.uuid4().hex[:8],
            "name": name[:60],
            "mac": mac,
            "ip": ip,
            "broadcast": broadcast,
            "wol_port": wol_port,
            "agent_port": agent_port,
            "agent_token": agent_token,
        }
        with self._lock:
            self._data["pcs"].append(pc)
            self._save_locked()
            return self._public_pc(pc)

    def update_pc(self, pc_id: str, payload: dict[str, Any]) -> dict[str, Any] | None:
        with self._lock:
            target = None
            for pc in self._data["pcs"]:
                if pc.get("id") == pc_id:
                    target = pc
                    break
            if target is None:
                return None
            if "name" in payload:
                name = str(payload.get("name") or "").strip()
                if not name:
                    raise ValueError("PC名を入力してください")
                target["name"] = name[:60]
            if "mac" in payload:
                target["mac"] = normalize_mac(str(payload.get("mac") or ""))
            if "ip" in payload:
                target["ip"] = str(payload.get("ip") or "").strip()
            if "broadcast" in payload:
                target["broadcast"] = str(payload.get("broadcast") or "255.255.255.255").strip() or "255.255.255.255"
            if "wol_port" in payload:
                wol_port = int(payload.get("wol_port") or 9)
                if not (1 <= wol_port <= 65535):
                    raise ValueError("WoLポートは1〜65535で指定してください")
                target["wol_port"] = wol_port
            if "agent_port" in payload:
                agent_port = int(payload.get("agent_port") or 8765)
                if not (0 <= agent_port <= 65535):
                    raise ValueError("エージェントポートは0〜65535で指定してください")
                target["agent_port"] = agent_port
            if "agent_token" in payload:
                new_token = str(payload.get("agent_token") or "").strip()
                if new_token:
                    target["agent_token"] = new_token
            self._save_locked()
            return self._public_pc(target)

    def delete_pc(self, pc_id: str) -> bool:
        with self._lock:
            before = len(self._data["pcs"])
            self._data["pcs"] = [pc for pc in self._data["pcs"] if pc.get("id") != pc_id]
            if len(self._data["pcs"]) == before:
                return False
            self._save_locked()
            return True


def make_handler(store: ConfigStore, auth_token: str):
    expected_token = auth_token.strip()

    class PowerControllerHandler(BaseHTTPRequestHandler):
        server_version = "PCPowerController/1.0"

        def log_message(self, format: str, *args: Any) -> None:
            print(f"[{self.log_date_time_string()}] {self.address_string()} {format % args}")

        def _send_json(self, status: int, data: dict[str, Any]) -> None:
            body = json.dumps(data, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _read_json(self) -> dict[str, Any]:
            length = int(self.headers.get("Content-Length") or 0)
            if length <= 0:
                return {}
            if length > 65536:
                raise ValueError("リクエストサイズが大きすぎます")
            raw = self.rfile.read(length).decode("utf-8", errors="replace")
            obj = json.loads(raw)
            if not isinstance(obj, dict):
                raise ValueError("JSONオブジェクトを指定してください")
            return obj

        def _check_auth(self) -> bool:
            if not expected_token:
                return True
            supplied = (self.headers.get("X-Auth-Token") or "").strip()
            if not supplied:
                auth_header = (self.headers.get("Authorization") or "").strip()
                if auth_header.lower().startswith("bearer "):
                    supplied = auth_header[7:].strip()
            if not supplied or not hmac.compare_digest(supplied, expected_token):
                self._send_json(401, {"error": "PIN / トークンが正しくありません"})
                return False
            return True

        def _serve_static(self, path: str) -> None:
            rel = "index.html" if path in ("", "/") else path.lstrip("/")
            if ".." in rel.split("/") or rel.startswith("/"):
                self._send_json(404, {"error": "Not found"})
                return
            file_path = (STATIC_DIR / rel).resolve()
            if not str(file_path).startswith(str(STATIC_DIR.resolve())) or not file_path.is_file():
                self._send_json(404, {"error": "Not found"})
                return
            suffix = file_path.suffix.lower()
            mime_map = {
                ".html": "text/html; charset=utf-8",
                ".css": "text/css; charset=utf-8",
                ".js": "application/javascript; charset=utf-8",
                ".json": "application/manifest+json; charset=utf-8",
                ".svg": "image/svg+xml",
                ".png": "image/png",
                ".ico": "image/x-icon",
            }
            content_type = mime_map.get(suffix) or mimetypes.guess_type(file_path.name)[0] or "application/octet-stream"
            data = file_path.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-cache" if suffix in (".html", ".js", ".css") else "public, max-age=3600")
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            path = parsed.path
            if path.startswith("/api/"):
                if not self._check_auth():
                    return
                if path == "/api/ping":
                    self._send_json(200, {"ok": True})
                    return
                if path == "/api/pcs":
                    self._send_json(200, {"pcs": store.list_public()})
                    return
                m = re.fullmatch(r"/api/pcs/([A-Za-z0-9_-]+)/status", path)
                if m:
                    pc = store.get_internal(m.group(1))
                    if not pc:
                        self._send_json(404, {"error": "PCが見つかりません"})
                        return
                    self._send_json(200, check_pc_status(pc))
                    return
                self._send_json(404, {"error": "Not found"})
                return
            self._serve_static(path)

        def do_POST(self) -> None:
            parsed = urlparse(self.path)
            path = parsed.path
            if not path.startswith("/api/"):
                self._send_json(404, {"error": "Not found"})
                return
            if not self._check_auth():
                return
            if path == "/api/pcs":
                try:
                    payload = self._read_json()
                    created = store.add_pc(payload)
                    self._send_json(201, {"pc": created})
                except (ValueError, json.JSONDecodeError) as exc:
                    self._send_json(400, {"error": str(exc)})
                return
            m = re.fullmatch(r"/api/pcs/([A-Za-z0-9_-]+)/(wake|reboot|shutdown)", path)
            if m:
                pc_id, action = m.group(1), m.group(2)
                pc = store.get_internal(pc_id)
                if not pc:
                    self._send_json(404, {"error": "PCが見つかりません"})
                    return
                if action == "wake":
                    try:
                        msg = send_wol(pc["mac"], pc.get("broadcast", "255.255.255.255"), int(pc.get("wol_port") or 9))
                        self._send_json(200, {"ok": True, "message": msg})
                    except (ValueError, OSError) as exc:
                        self._send_json(500, {"error": f"WoL送信に失敗しました: {exc}"})
                    return
                ok, msg, extra = call_agent(pc, action)
                if ok:
                    resp: dict[str, Any] = {"ok": True, "message": msg}
                    if extra and "dry_run" in extra:
                        resp["dry_run"] = bool(extra["dry_run"])
                    self._send_json(200, resp)
                else:
                    self._send_json(502, {"error": msg})
                return
            self._send_json(404, {"error": "Not found"})

        def do_PUT(self) -> None:
            parsed = urlparse(self.path)
            path = parsed.path
            if not path.startswith("/api/"):
                self._send_json(404, {"error": "Not found"})
                return
            if not self._check_auth():
                return
            m = re.fullmatch(r"/api/pcs/([A-Za-z0-9_-]+)", path)
            if m:
                try:
                    payload = self._read_json()
                    updated = store.update_pc(m.group(1), payload)
                    if updated is None:
                        self._send_json(404, {"error": "PCが見つかりません"})
                    else:
                        self._send_json(200, {"pc": updated})
                except (ValueError, json.JSONDecodeError) as exc:
                    self._send_json(400, {"error": str(exc)})
                return
            self._send_json(404, {"error": "Not found"})

        def do_DELETE(self) -> None:
            parsed = urlparse(self.path)
            path = parsed.path
            if not path.startswith("/api/"):
                self._send_json(404, {"error": "Not found"})
                return
            if not self._check_auth():
                return
            m = re.fullmatch(r"/api/pcs/([A-Za-z0-9_-]+)", path)
            if m:
                if store.delete_pc(m.group(1)):
                    self._send_json(200, {"ok": True})
                else:
                    self._send_json(404, {"error": "PCが見つかりません"})
                return
            self._send_json(404, {"error": "Not found"})

    return PowerControllerHandler


def main() -> None:
    parser = argparse.ArgumentParser(description="PC Power Controller Web Server")
    parser.add_argument("--host", default="0.0.0.0", help="バインド先ホスト（既定: 0.0.0.0）")
    parser.add_argument("--port", type=int, default=8080, help="待ち受けポート（既定: 8080）")
    parser.add_argument(
        "--token",
        default=os.environ.get("PC_CTRL_TOKEN", "1234"),
        help="Web UIアクセス用PIN/トークン（既定: 1234）",
    )
    parser.add_argument(
        "--config",
        default=str(BASE_DIR / "config.json"),
        help="PC一覧保存ファイル（既定: ./config.json）",
    )
    args = parser.parse_args()

    store = ConfigStore(Path(args.config))
    handler = make_handler(store, args.token)
    server = ThreadingHTTPServer((args.host, args.port), handler)

    print("=" * 56)
    print(" PC 電源コントローラー サーバー起動")
    print("=" * 56)
    for ip in list_local_ipv4_addresses():
        print(f" スマホで開くURL : http://{ip}:{args.port}")
    print(f" 接続PIN/トークン : {args.token}")
    print(f" 設定ファイル     : {args.config}")
    print(" 終了するには Ctrl+C を押してください。")
    print("=" * 56)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nサーバーを終了します。")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
