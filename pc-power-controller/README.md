# PC 電源コントローラー（スマホ対応 PWA + Python）

Android スマホや PC のブラウザから、LAN 内（または Tailscale 経由）の PC を **起動（Wake-on-LAN）・再起動・シャットダウン** できるツールです。  
**Python 3 標準ライブラリのみ** で動作するため、`pip install` やビルド作業は一切不要です。

- **わかりやすい手順ページ（GitHub Pages）**: https://yuuja50-ui.github.io/giftflow-apk/pc-power-controller/
- **一式まとめてダウンロード（ZIP）**: https://raw.githubusercontent.com/yuuja50-ui/giftflow-apk/main/pc-power-controller/pc-power-controller.zip

---

## 仕組み

```text
[Androidスマホ (Chrome / PWA)]
        │  HTTP (PIN認証)
        ▼
[server.py]  ← 常時起動デバイス推奨（Raspberry Pi / ミニPC / NAS 等）
   ├── 起動 (WoL) ──────────────▶ UDP ポート9 マジックパケット (電源オフ中のPCへ)
   └── 再起動 / シャットダウン ──▶ HTTP POST (トークン認証) ──▶ [pc_agent.py] (対象PC)
```

- **起動（Wake-on-LAN）**：電源オフ中の PC へ `server.py` から UDP マジックパケット（102バイト・ポート9）を送って起動します。
- **再起動 / シャットダウン**：対象 PC で動かす軽量エージェント `pc_agent.py` へ認証付きリクエストを送って実行します。

---

## 3ステップで始める

### ① ZIP をダウンロードして解凍
[pc-power-controller.zip](https://raw.githubusercontent.com/yuuja50-ui/giftflow-apk/main/pc-power-controller/pc-power-controller.zip) をダウンロードし、好きなフォルダに解凍します。  
（Python 3 が必要です。未インストールなら公式サイトから入れてください）

### ② サーバーとエージェントを起動

**Windows の場合（ダブルクリックでOK）**
- サーバー側：`サーバーを起動.bat`（既定ポート `8080`、既定 PIN `1234`）
- 操作対象の PC 側：`操作対象PCエージェントを起動.bat`（既定ポート `8765`、既定トークン `agent1234`）
- 電源を切らずに動作確認したいとき：`テスト起動（電源オフなし）.bat`

**コマンドで起動する場合（Windows / Linux / macOS）**
```bash
# Webサーバー起動
python3 server.py --port 8080 --token 任意のPIN

# 操作対象PCでエージェント起動（--dry-run でテストモード）
python3 pc_agent.py --port 8765 --token 任意のトークン
```

### ③ スマホで開いてホーム画面に追加
1. サーバー起動時に表示される URL（例：`http://192.168.11.XX:8080`）を Android の **Chrome** で開きます。
2. メニュー `⋮` → **「ホーム画面に追加」** をタップすると、アプリのようにフルスクリーン起動できます。
3. 右上の **「PIN」** にサーバー PIN（初期値 `1234`）を入力して保存します。
4. 右上の **「＋ 追加」** から、エージェント起動時に表示された **IPアドレス・MACアドレス・トークン** を登録します。

---

## Wake-on-LAN（電源オフから起動）の事前設定

### Windows 側の設定
1. **デバイスマネージャー** → ネットワークアダプター（有線 LAN 推奨）→ プロパティ
2. **「電源の管理」** タブ：
   - 「電力の節約のために、コンピューターでこのデバイスの電源をオフにできるようにする」にチェック
   - 「このデバイスで、コンピューターのスタンバイ状態を解除できるようにする」にチェック
   - 「Magic Packet でのみ、コンピューターのスタンバイ状態を解除できるようにする」にチェック
3. **「詳細設定」** タブ：
   - 「Wake on Magic Packet」や「WOL / マジックパケット」を **有効（Enabled）**
4. **コントロールパネル → 電源オプション → 電源ボタンの動作を選択する**：
   - **「高速スタートアップを有効にする」のチェックを外す**（重要）

### BIOS / UEFI 側の設定
- `Wake on LAN` / `Resume by PCI-E Device` / `Power On by PCIe` を **Enabled**
- `ErP Ready` / `Deep Sleep` を **Disabled**（オンだと電源オフ中に LAN 通電が止まります）

---

## 外出先（モバイル回線）から操作するには

ルーターのポート開放はセキュリティ上危険なため、**Tailscale** または **WireGuard** などの VPN 経由で `server.py` の Tailscale IP（`http://100.x.x.x:8080`）へアクセスすることを強くおすすめします。

---

## ファイル構成

| ファイル | 役割 |
|---|---|
| `server.py` | Web UI 配信・WoL 送信・死活監視・PIN 認証・PC 一覧保存（`config.json`） |
| `pc_agent.py` | 操作対象 PC 側エージェント（Windows / Linux / macOS・`--dry-run` 対応） |
| `static/index.html` / `style.css` / `app.js` | スマホ対応 UI（確認モーダル・複数 PC 管理・15秒自動更新） |
| `static/manifest.json` / `sw.js` / `icon.svg` | PWA（ホーム画面追加）対応ファイル |
| `サーバーを起動.bat` | Windows 用サーバー起動バッチ |
| `操作対象PCエージェントを起動.bat` | Windows 用エージェント起動バッチ |
| `テスト起動（電源オフなし）.bat` | Windows 用テスト起動バッチ（`--dry-run`） |
