# ClipBridge

Androidでコピーまたは共有したテキストを、Cloud Firestore経由でWindows PCのクリップボードへ入れる個人用ツールです。Sparkプランの無料枠で動かす想定です。Cloud Functionsは使いません。

## 全体の流れ

1. スマホのPWAが、Firestoreの `inbox/{パスコード}` に最新テキストを1件上書きする。
2. PCの `main.py` がその文書を監視し、起動より後の更新だけをクリップボードへ書く。
3. 直近の送信履歴はスマホの `localStorage` だけに残す。Firestoreには最新1件しか置かない。

```text
Android PWA --書き込み--> Firestore inbox/{パスコード} --監視--> Windows main.py --書き込み--> クリップボード
```

パスコードは次の3か所で、同じ文字列にします。

| 場所 | ファイルまたは画面 |
| --- | --- |
| Firestoreルール | `firestore.rules` の `expectedPasscode()` |
| スマホ | 初回に表示されるパスコード入力。この端末の `localStorage` に保存される |
| PC | `pc/config.json` の `passcode` |

使える文字は英数字、ハイフン、アンダースコアだけです。16文字以上128文字以下にしてください。テンプレートの `REPLACE_WITH_YOUR_PASSPHRASE` のままでは、ルールもスマホもPCも拒否します。

## セキュリティ

公開したウェブアプリのFirebase設定（apiKeyなど）は、ページを開けば誰でも見られます。文書IDを `latest` のように固定すると、ルールが「保存済みのtokenが秘密と一致するか」だけだと、一度書き込まれた中身をプロジェクトIDを知る人が読めてしまいます。

そのため文書ID自体をパスコードにしています。パスコードを知らない相手は文書の場所が分かりません。ルールは一覧取得と削除を拒否し、初期値や短すぎる文字列も拒否します。書き込みは `text` / `token` / `source` / `updatedAt` だけで、`updatedAt` はサーバー時刻と一致する必要があります。

PC側の `firebase-admin` はセキュリティルールを通りません。サービスアカウント鍵はPCの中だけに置き、HostingやGitには置かないでください。鍵を持っている人はデータベースを読めます。

パスコードを知っている人も、最新の1件は読めます。短い単語や使い回しのパスワードは避け、次のコマンドで作った文字列を使ってください。

```powershell
python -c "import secrets; print(secrets.token_urlsafe(18))"
```

ログ `pc/clipsync.log` には、反映したテキストの文字数と先頭20文字が出ます。ログファイルも他人に見せないでください。

## 1. Firebaseプロジェクトを作る

1. [Firebaseコンソール](https://console.firebase.google.com/)でプロジェクトを追加する。
2. Googleアナリティクスはオフでよい。
3. 料金プランは **Spark** のままにする。このツールはBlaze（従量課金）に上げなくてよい。コンソールが課金の有効化を求めてきた場合は、Firestore以外の有料機能を有効にしようとしていないか確認する。
4. **ビルド > Firestore Database > データベースの作成**。
5. モードは **本番環境**。テストモードのままだと、期限後に読めなくなったり、逆に期限中は誰でも読めてしまいます。
6. ロケーションは **asia-northeast2（大阪）**。大阪が出ない場合は **asia-northeast1（東京）**。ここは後から変更できません。
7. **アプリチェックは有効にしない。** 有効にすると、このパスコード方式では送信できません。

## 2. パスコードをルールへ入れる

`firestore.rules` のこの部分だけを、手順の前に作ったパスコードへ置き換えます。引用符は残します。

```text
function expectedPasscode() {
  return "ここにパスコード";
}
```

初期値のまま `firebase deploy` しないでください。この文字列はテンプレートとしてリポジトリに入っています。公開リポジトリへpushする場合も、置き換え後の `firestore.rules` はコミットしないでください。

## 3. ウェブアプリの設定

1. プロジェクト設定（歯車）> 全般 > マイアプリ > **ウェブアプリを追加**。
2. アプリのニックネームは `ClipBridge` などでよい。Hostingのチェックは、このあとCLIでデプロイするならオフでもよい。
3. 表示された `firebaseConfig` をコピーする。
4. `web/firebase-config.example.js` を `web/firebase-config.js` という名前でコピーし、値を貼り付ける。

```powershell
cd C:\Users\yuyap\Projects\private\ClipSync\clip-bridge
Copy-Item web\firebase-config.example.js web\firebase-config.js
```

`firebase-config.js` にパスコードは書かないでください。apiKeyは秘密情報ではありません。秘密はパスコードと、PCに置くサービスアカウント鍵です。

## 4. Hostingとルールをデプロイする

Node.js LTSとFirebase CLIを入れます。

```powershell
npm install -g firebase-tools
firebase login
cd C:\Users\yuyap\Projects\private\ClipSync\clip-bridge
firebase use --add
```

`firebase use --add` でこのプロジェクトを選ぶと `.firebaserc` ができます。手で作る場合は `.firebaserc.example` を `.firebaserc` にコピーし、プロジェクトIDを書き換えます。

```powershell
firebase deploy --only firestore:rules,hosting
```

完了すると `https://プロジェクトID.web.app` が表示されます。スマホではこのURLだけを使ってください。`firebaseapp.com` と両方開くと、パスコードの保存先が別になります。

ルールだけ直したときは、次だけで再デプロイできます。

```powershell
firebase deploy --only firestore:rules
```

CLIを使わずルールだけコンソールへ貼る場合は、Firestore > ルール に `firestore.rules` の内容を貼って公開します。HostingはCLIが必要です。

GitHub Pagesでも `web` フォルダの中身を配信できます。その場合も `firebase-config.js` を含め、`pc` フォルダとサービスアカウント鍵はアップロードしないでください。共有メニュー連携は、Service Workerが配信されている必要があります。まずFirebase Hostingで動かすのが確実です。

## 5. スマホで使う

Chromeで `https://プロジェクトID.web.app` を開きます。ファイルを直接開く（`file://`）と動きません。

1. パスコードを保存する。状態が「Firebaseの設定を確認してください」のままなら、`firebase-config.js` を直してHostingを再デプロイする。
2. 「送信できます」になったら、中央の **貼り付けて送信** をタップする。クリップボードを読めない場合は、下の欄を長押しして貼り付け、**この内容を送信** を押す。
3. 成功すると「PCへ送りました。」と出る。直近8件は画面下に残る。項目をタップすると入力欄へ戻る。履歴を消しても、PCへ届いた最新の文書はFirestoreに残る。
4. 共有メニューから使うには、Chromeのメニューで **アプリをインストール** または **ホーム画面に追加** する。インストールしたあとに、ほかのアプリの共有先へ ClipBridge が出る。
5. 共有で開くと、本文があればそれを、URLだけならURLを、自動送信する。パスコード未設定のときは、保存した直後に送る。

共有はインストール済みのPWAと、起動しているService Workerが受け取ります。ブラウザのタブを開いただけでは、共有先に出ないことがあります。長い文章はURLに載せず、POSTで受け取るので、クエリ文字列の長さで切れません。1件の上限は10万文字です。

## 6. PCで受け取る

Python 3.11以上（python.orgの64bit）を入れます。Microsoft Store版で `firebase-admin` のインストールに失敗する場合は、python.org版に切り替えてください。

サービスアカウント鍵:

1. プロジェクト設定 > **サービスアカウント**。
2. **新しい秘密鍵の生成**。
3. ダウンロードしたJSONを `pc/serviceAccount.json` として保存する。ファイル名は変えてもよいが、その場合は `config.json` の `serviceAccountPath` を合わせる。

```powershell
cd C:\Users\yuyap\Projects\private\ClipSync\clip-bridge\pc
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item config.example.json config.json
```

`config.json` の `passcode` を、ルールと同じ文字列にします。`serviceAccountPath` は `serviceAccount.json` のままでよいです。

```powershell
.\.venv\Scripts\python.exe main.py --check
.\.venv\Scripts\python.exe main.py
```

`--check` は設定ファイルだけを見て終了します。Firestoreには接続しません。

常駐を始めると、次のようなログがコンソールと `pc/clipsync.log` に出ます。

```text
2026-12-13 04:21:05 INFO 監視を開始しました。2026-12-13 04:21:05 より後に届いたテキストだけをクリップボードへ入れます。
2026-12-13 04:21:06 INFO 送信を待っています。この画面を閉じると停止します。
2026-12-13 04:21:06 INFO 起動前の既存データのためスキップしました。
2026-12-13 04:30:12 INFO 受信 12文字 「こんにちは」
```

起動時刻より前の `updatedAt` はクリップボードへ書きません。同じ更新の再通知（通信のやり直し）も、一度反映した時刻ならスキップします。スマホからもう一度送ると時刻が新しくなるので、同じ文章でも再度コピーします。

Windowsのクリップボードへ入れるとき、改行はCRLFに揃えます。文字数のログは、揃える前の文字数です。

このウィンドウで受信できることを確認してから、次の自動起動へ進んでください。確認中のウィンドウは閉じてから自動起動します。二重起動はロックファイルで拒否します。

環境変数でも設定を上書きできます。両方あるときは環境変数が優先です。

| 変数 | 内容 |
| --- | --- |
| `CLIPSYNC_PASSPHRASE` | パスコード |
| `CLIPSYNC_SERVICE_ACCOUNT` | サービスアカウント鍵のパス |
| `CLIPSYNC_CONFIG` | `config.json` のパス |

## 7. Windowsへログオンしたときに自動起動する

タスクスケジューラの「サービス」としては登録しないでください。サービスはログオン中のユーザーと別セッションで動き、見えているクリップボードへ書けません。スタートアップフォルダは、ログオンしたユーザーのセッションで動きます。

使うPythonは、必ず仮想環境の `pythonw.exe` です。システムの `pythonw.exe` だと `firebase-admin` が見つかりません。`pythonw.exe` はコンソールを出しません。動作確認は `pc/clipsync.log` を見ます。

このPCで仮想環境を作ったあとのパスは、次です。

```text
C:\Users\yuyap\Projects\private\ClipSync\clip-bridge\pc\.venv\Scripts\pythonw.exe
```

### スタートアップにショートカットを置く

1. `Win + R` で `shell:startup` を開く。
2. フォルダ内で右クリック > 新規 > ショートカット。
3. リンク先は、次を1行で入れる。パスにスペースがあるため引用符が必要です。

```text
"C:\Users\yuyap\Projects\private\ClipSync\clip-bridge\pc\.venv\Scripts\pythonw.exe" "C:\Users\yuyap\Projects\private\ClipSync\clip-bridge\pc\main.py"
```

4. 名前は `ClipBridge`。
5. 作ったショートカットを右クリック > プロパティ > **作業フォルダー** を `C:\Users\yuyap\Projects\private\ClipSync\clip-bridge\pc` にする。

作業フォルダーが違うと、`config.json` とログの場所がずれます。`main.py` 自体はスクリプトの場所を基準に設定を読むので、作業フォルダーが違っても設定は読めます。ログも `pc` フォルダに出ます。

上のショートカットは `pythonw.exe` を直接起動します。

### PowerShellから起動する場合

`pythonw.path` に実行ファイルの場所を書いておき、PowerShellから起動する方法です。`.ps1` をダブルクリックしても動きません。スタートアップに置くのは、次のリンク先を持つショートカットです。

```text
powershell.exe -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "C:\Users\yuyap\Projects\private\ClipSync\clip-bridge\pc\start-background.ps1"
```

1. `pc/pythonw.path.example` を `pc/pythonw.path` にコピーする。
2. 1行目を、仮想環境の `pythonw.exe` のフルパスに書き換える。
3. 上のリンク先でショートカットを作り、スタートアップフォルダへ置く。作業フォルダーは空でよい。スクリプトが自分の場所を基準にする。

パスが見つからないときはメッセージを出して終了します。`-ExecutionPolicy Bypass` はこの起動だけに効き、PC全体の実行ポリシーは変えません。

停止するときは、タスクマネージャーで該当の `pythonw.exe` を終了します。ログの時刻が止まることで、止まったことを確認できます。

## 8. 動作確認

1. PCで `main.py` を起動し、「起動前の既存データのためスキップしました。」または「ドキュメントはまだありません。」と出ることを確認する。この時点でメモ帳のクリップボードは変わらない。
2. スマホで短い文字列を送る。
3. PCのログに `受信 N文字 「...」` と出る。
4. メモ帳などで貼り付け、同じ文字列になることを確認する。
5. PCを起動したまま、スマホからもう一度別の文字列を送る。貼り付け結果が入れ替わる。
6. 共有を試す場合は、PWAをインストールしたあと、Chromeでページを共有し、ClipBridgeを選ぶ。

PCの時計が大幅にずれていると、起動前のデータを新しいと誤認したり、送った直後のデータを古いと無視したりします。Windowsの「時刻を自動的に設定する」をオンにしてください。

## パスコードを変える

1. `firestore.rules` の `expectedPasscode()` を変えて `firebase deploy --only firestore:rules`。
2. スマホの **設定** で保存し直す。
3. `pc/config.json` を変えて `main.py` を起動し直す。

古い文書は `inbox/{古いパスコード}` に残ります。ルールでは削除できないので、消す場合はFirebaseコンソールからその文書を削除してください。新しいパスコードの文書は、次の送信まで存在しません。

## 制限

- 1件あたり10万文字まで。Firestoreの文書上限より小さくしてあります。
- 画像やファイルの共有には対応していません。
- 送信のたびに書き込み1回、PCがそれを受け取ると読み取り1回です。監視中も、更新がなければ読み取りは増えません。再接続したときに既存の1件を読み直すことはあります。個人の回数ならSparkの無料枠に収まる想定です。現在の枠はFirebaseの料金ページで確認してください。
- 受信側はWindows向けです。クリップボード操作に `pyperclip` を使います。

## トラブルシューティング

| 症状 | 確認すること |
| --- | --- |
| スマホが「拒否されました」 | 3か所のパスコードが一致しているか。ルールをデプロイしたか。初期値のままではないか。文字種が条件を外れていないか |
| 「Firebaseの設定を確認してください」 | `web/firebase-config.js` があるか。空欄のままデプロイしていないか |
| 貼り付けて送信が失敗する | Chromeか。HTTPSか。権限を拒否していないか。だめなら下の欄へ長押し貼り付け |
| 共有先に出ない | PWAをインストールしたか。Chromeか。一度アプリを開き、Service Workerが入ってから共有し直す |
| 共有したのに空と言われる | アプリを強制停止して開き直し、もう一度共有する。Service Workerが古いとPOSTを取りこぼす |
| PCがすぐ終了する | `clipsync.log` を見る。`python main.py --check` を、仮想環境の `python.exe` で実行する |
| `firebase-admin` や `pyperclip` がない | システムの `pythonw.exe` を使っている。`.venv\Scripts\pythonw.exe` に変える |
| すでに起動しています | 先に起動した `pythonw.exe` が残っている。タスクマネージャーで終了する |
| 送ったのに貼り付かない | PC側のログ時刻が起動より前になっていないか。時計を合わせる。`main.py` が起動しているか |
| 起動した瞬間に古い文が貼り付く | ログにスキップが出ているか。出ていない場合はPCの時計が未来になっていないか |
| pipがgrpcのビルドで失敗する | Pythonを3.11〜3.13の64bit公式版にする。ホイールが無い版ではC++のビルドが必要になる |

## 文書の形

パスは `inbox/{パスコード}` です。フィールドは次だけです。

| フィールド | 内容 |
| --- | --- |
| `text` | 送った文字列 |
| `token` | パスコードと同じ文字列 |
| `source` | `paste`（貼り付け）、`share`（共有）、`manual`（手入力） |
| `updatedAt` | サーバー時刻 |

## ファイル

```text
clip-bridge/
├── README.md
├── firestore.rules
├── firebase.json
├── .firebaserc.example
├── .gitignore
├── web/
│   ├── index.html
│   ├── style.css
│   ├── app.js
│   ├── manifest.json
│   ├── sw.js
│   ├── firebase-config.example.js
│   ├── generate_icon.py
│   ├── icon.png
│   ├── icon-192.png
│   └── icon-maskable.png
└── pc/
    ├── main.py
    ├── requirements.txt
    ├── config.example.json
    ├── pythonw.path.example
    └── start-background.ps1
```

アイコンを描き直すときは `web` フォルダで `python generate_icon.py` を実行します。PWAのインストール要件のため、192pxと512px、およびAndroidのマスク用アイコンも一緒に出力します。

Gitの管理対象にしないものは `.gitignore` に入れてあります。`web/firebase-config.js`、`pc/config.json`、`pc/serviceAccount.json`、`pc/.venv`、`pc/clipsync.log`、`pc/pythonw.path`、`.firebaserc` です。
