#!/usr/bin/env python3
"""Lightweight PC Agent for remote reboot and shutdown.

Python 3 standard library only. Supports Windows / Linux / macOS.
"""
from __future__ import annotations

import argparse
import hmac
import json
import os
import platform
import shutil
import socket
import subprocess
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import urlparse


def get_primary_ip() -> str:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"


def get_default_mac() -> str:
    node = uuid.getnode()
    return ":".join(f"{(node >> shift) & 0xFF:02X}" for shift in range(40, -1, -8))


def execute_power_action(action: str, dry_run: bool) -> None:
    if dry_run:
        print(f"[DRY-RUN] 実行予定の操作: {action}（実際には電源操作しません）")
        return
    system = platform.system().lower()
    if system == "windows":
        cmd = ["shutdown", "/r", "/t", "1"] if action == "reboot" else ["shutdown", "/s", "/t", "1"]
    elif system == "darwin":
        cmd = ["shutdown", "-r", "now"] if action == "reboot" else ["shutdown", "-h", "now"]
    else:
        if shutil.which("systemctl"):
            cmd = ["systemctl", "reboot"] if action == "reboot" else ["systemctl", "poweroff"]
        else:
            cmd = ["shutdown", "-r", "now"] if action == "reboot" else ["shutdown", "-h", "now"]
    print(f"[EXEC] {cmd}")
    try:
        subprocess.Popen(cmd)
    except OSError as exc:
        print(f"[ERROR] コマンド実行失敗: {exc}")


def make_agent_handler(token: str, dry_run: bool):
    expected = token.strip()
    hostname = socket.gethostname()
    os_name = f"{platform.system()} {platform.release()}"

    class AgentHandler(BaseHTTPRequestHandler):
        server_version = "PCPowerAgent/1.0"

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

        def _check_auth(self) -> bool:
            if not expected:
                return True
            supplied = (self.headers.get("X-Agent-Token") or "").strip()
            if not supplied:
                auth_header = (self.headers.get("Authorization") or "").strip()
                if auth_header.lower().startswith("bearer "):
                    supplied = auth_header[7:].strip()
            if not supplied or not hmac.compare_digest(supplied, expected):
                self._send_json(401, {"error": "エージェントトークンが正しくありません"})
                return False
            return True

        def do_GET(self) -> None:
            path = urlparse(self.path).path
            if path == "/health":
                self._send_json(
                    200,
                    {
                        "ok": True,
                        "hostname": hostname,
                        "os": os_name,
                        "dry_run": dry_run,
                    },
                )
                return
            self._send_json(404, {"error": "Not found"})

        def do_POST(self) -> None:
            path = urlparse(self.path).path
            if path not in ("/reboot", "/shutdown"):
                self._send_json(404, {"error": "Not found"})
                return
            if not self._check_auth():
                return
            action = "reboot" if path == "/reboot" else "shutdown"
            label = "再起動" if action == "reboot" else "シャットダウン"
            msg = f"テストモード: {label}を受け付けました（実際には実行しません）" if dry_run else f"{label}を開始します"
            self._send_json(200, {"ok": True, "action": action, "dry_run": dry_run, "message": msg})
            timer = threading.Timer(1.0, execute_power_action, args=(action, dry_run))
            timer.daemon = True
            timer.start()

    return AgentHandler


def main() -> None:
    parser = argparse.ArgumentParser(description="PC Power Controller Agent")
    parser.add_argument("--host", default="0.0.0.0", help="バインド先ホスト（既定: 0.0.0.0）")
    parser.add_argument("--port", type=int, default=8765, help="待ち受けポート（既定: 8765）")
    parser.add_argument(
        "--token",
        default=os.environ.get("PC_AGENT_TOKEN", "agent1234"),
        help="認証トークン（既定: agent1234）",
    )
    parser.add_argument("--dry-run", action="store_true", help="実際には電源操作を行わないテストモード")
    args = parser.parse_args()

    server = ThreadingHTTPServer((args.host, args.port), make_agent_handler(args.token, args.dry_run))
    print("=" * 56)
    print(" PC 電源エージェント起動" + ("【テストモード】" if args.dry_run else ""))
    print("=" * 56)
    print(f" PC名         : {socket.gethostname()}")
    print(f" IPアドレス   : {get_primary_ip()}")
    print(f" MACアドレス  : {get_default_mac()}  （※環境により要確認）")
    print(f" ポート       : {args.port}")
    print(f" トークン     : {args.token}")
    print(" ※ 上のIP・MAC・トークンをスマホ画面の「＋ 追加」に登録してください。")
    print(" 終了するには Ctrl+C を押してください。")
    print("=" * 56)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nエージェントを終了します。")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
