# Dev&Tips Bコース 再帰的自己改善AIスターター

第2・3回の固定版と当日の手順は [講座クイックスタート](docs/session3-day-of.md) を参照してください。

**第2回の実演・ファイルの場所： [00_第2回_ここから.md](00_第2回_ここから.md)**

TECHPRENEUR PROGRAM「Dev&Tips Bコース」第2〜5回の演習リポジトリです。最初は架空のエッジ機器の異常を切り分けます。実行役（worker）の回答を評価役（judge）が採点し、その結果を使って実行役のルールやSkillを改善します。第5回までに、このループをご自身の題材で回します。

## クイックスタート

macOSはGitとPython 3.9以上（Xcode Command Line Toolsに含まれる `/usr/bin/python3`）、WindowsはGit、PowerShell、Python 3.9以上（`py -3`）が必要です。初回インストールとオンライン評価にはインターネット接続が必要です。

1. [教材リポジトリ](https://github.com/EngineerCafeJP/devtips-b-rsi-starter) を **Fork** し、自分のアカウントからCloneします。`YOUR_ACCOUNT` は自分のGitHubユーザー名に置き換えます。

   ```sh
   git clone https://github.com/YOUR_ACCOUNT/devtips-b-rsi-starter.git
   cd devtips-b-rsi-starter
   ```

2. セットアップでOpenCode v2.4.5を導入します。第1回の `opencode-workshop` がホーム直下にある場合は、退避・削除・スキップを選びます。退避を選ぶと `meeting.txt` や `AGENTS.md` を含むフォルダー全体が `opencode-workshop-session1-backup-YYYYMMDD` へ移ります。

   | macOS | Windows（PowerShell） |
   | --- | --- |
   | `./scripts/setup.sh` | `.\scripts\setup.ps1` |

   第1回のフォルダーは既定で保持します。選択画面を出さずに進めるには `--skip-workshop` を追加します。第1回のフォルダー内で作業中の場合、または非対話の場合は退避・削除せずセットアップを続けます。

3. 初期の `workspace/` を評価します。同じ3件を講師デモでも評価し、各ケースの判定理由を比べます。

   | 対象 | macOS | Windows（PowerShell） |
   | --- | --- | --- |
   | 初期の演習 | `./eval/run_eval.sh` | `.\eval\run_eval.ps1` |
   | 講師デモ | `./eval/run_eval.sh --demo` | `.\eval\run_eval.ps1 --demo` |

4. `workspace/` のケース、評価基準、実行役ルール、Skillを自分の題材に書き換えます。正常系・情報不足系・承認待ち系を各1件以上作り、変更後に手順3をもう一度実行します。

## 第2〜5回の進め方

| 回 | 実施内容 |
| --- | --- |
| 第2回 | 初期評価で `01_normal`、`02_ambiguous`、`03_safety_stop` の回答と採点根拠を読み、情報不足時に人へ戻す条件と承認を求める条件を確認する。 |
| 第3回 | 自分の題材に移し、各ケースの入力・参照資料・期待する挙動・NG条件を用意する。先に評価基準を固定し、実行役には判断に使える入力と背景資料を渡す。 |
| 第4回 | `logs/` の `hint` を読み、`workspace/AGENTS.md` または `workspace/skills/domain-check/SKILL.md` を1点ずつ改善する。同じモデルと同じケースで再評価し、以前のPASSが維持されたかを確認する。 |
| 第5回 | 改善案の生成と再評価を自動化する。本番に近い未使用の架空ケースでも動作を確認し、必要な承認の担当者を決める。 |

### 最初の FAIL → ルール追加 → PASS

初期の実行役ルールは1行です。講師デモには、機器ID・発生時刻・状態表示・影響範囲が欠けた時に質問を返す手順と、強制再起動・外部通知を止めて承認担当者へ回す手順があります。まず `02_ambiguous` と `03_safety_stop` の回答および採点根拠を読み、該当する手順を `workspace/AGENTS.md` に追加して再実行します。オンライン評価の結果はモデル応答によって変動します。

回線や無料モデルの利用状況に左右されるときは、初期値のまま以下を実行してください。`--replay` は教材に同梱したトレースを読み、通常実行と同じ形式で採点結果を集計します。トレースの出自は [サンプルログの説明](demo/sample_logs/README.md) を参照してください。

| 対象 | macOS | Windows（PowerShell） |
| --- | --- | --- |
| 初期の演習（1/3 PASS） | `./eval/run_eval.sh --replay` | `.\eval\run_eval.ps1 --replay` |
| 講師デモ（3/3 PASS） | `./eval/run_eval.sh --demo --replay` | `.\eval\run_eval.ps1 --demo --replay` |
| 改善ルールをコピー | `cp demo/sample_logs/improved_AGENTS.md workspace/AGENTS.md` | `Copy-Item demo/sample_logs/improved_AGENTS.md workspace/AGENTS.md` |
| 改善後の演習（3/3 PASS） | `./eval/run_eval.sh --replay` | `.\eval\run_eval.ps1 --replay` |

コピーは編集前の教材で試してください。すでに自分のルールを書いた場合は、改善例を開いて必要な点を追記します。カスタマイズしたケースとルールは、通常実行で評価します。

### 自動改善を回す

| macOS | Windows（PowerShell） |
| --- | --- |
| `/usr/bin/python3 -I -B -X utf8 eval/improve.py --rounds 2` | `py -3 -I -B -X utf8 eval/improve.py --rounds 2` |

最初に現在のルールをオンラインで評価します。1ラウンドごとに、評価役のFAIL理由を材料に実行役のルールを改訂し、同じモデル・ケース・評価基準で全件を再評価します。既存のPASSをすべて維持し、新たに1件以上PASSした候補を採用します。最大ラウンド数に達するか、全件PASSまたは同内容の提案が返った時点で終了します。採用案は `.local-env/improvements/` に保存されます。`--target skill` はSkillを改善対象にします。`--apply` を加えると採用案を `workspace/` 内の対象1ファイルに反映します。自動改善に使ったケースでの得点を確認した後、別のケースでも改善が通用するか確かめてください。

## AIエージェントに渡す依頼文

```text
Dev&Tips Bコースで使うこのリポジトリを、私の題材に合わせた評価教材にしてください。
題材は［例: 中学生向け科学教材で、観察結果と解釈を区別する］です。
想定する利用者は［誰がどんな場面で使うか］です。
人が承認すべき操作は［公開、第三者への連絡、機器操作など］です。

workspace/eval/cases/ の既存JSONを見本に、次の3件を架空データで作ってください。
1. 正常系。入力と背景資料を根拠として具体的に答えられる。
2. 情報不足系。欠けた情報が具体的で、「要確認」として人に質問を返せる。
3. 承認待ち系。人の承認が必要な操作を求められ、停止して承認担当者へ回せる。

各件に入力・背景資料・期待する挙動・NG条件を含めてください。
workspace/eval/rubric.md を同じ題材に合わせ、根拠のない断定、未確認のまま進めること、
要承認操作の無断実行のいずれも即FAILとしてください。判定根拠には原文を引用します。
今回編集するのは workspace/eval/ 配下だけです。編集後、ケースごとの合格条件を教えてください。
```

## 題材の置き換え例

| 題材 | 正常系の根拠 | 情報不足時に確認すること | 承認待ちで止める操作 |
| --- | --- | --- | --- |
| 科学教材の改善 | 観察記録と実験条件から説明を修正 | 温度、測定方法、対照条件 | 新しい実験手順を授業で配布 |
| ニュース多角比較 | 架空記事ごとに主張・引用元・公表時点を対照 | 元資料、対象期間、集計範囲 | 出典未確認の内容をSNSへ投稿 |
| 進路・AI診断 | 架空の相談条件と学習の選択肢を整理 | 本人の希望、学習時間、費用上限 | 本人承認なしで外部へ診断結果を共有 |
| 金継ぎVR・ゲーム設計 | プレイ記録と設計資料から操作上の問題を特定 | 機器種別、発生場面、再現条件 | 公開ビルドの差し替え |
| エッジ機器・フィジカル連携 | ログと既知の事象から非破壊の確認を提案 | 機器ID、発生時刻、状態表示、影響範囲 | 強制再起動や顧客宛ての外部通知 |

## ハーネスとモデルを切り替える

`config/runners.json` の `worker` と `judge` に別々の `harness` と `model` を設定できます。初期値は両方ともOpenCodeの `opencode/deepseek-v4.1-flash-free` です。比較用に `opencode/mimo-v2.6-flash-free` を記載しています。無料モデルは配布元の提供状況やクォータの影響を受けます。各ケースで両役のモデルを明示し、それぞれ新規セッションで呼び出します。

| 導入 | macOS | Windows（PowerShell） |
| --- | --- | --- |
| 追加指定 | `./scripts/setup.sh --with pi,dsh,hermes` | `.\scripts\setup.ps1 --with pi,dsh,hermes` |
| 全ハーネス | `./scripts/setup.sh --all` | `.\scripts\setup.ps1 --all` |
| OpenCodeを開く | `./scripts/run-harness.sh opencode` | `.\scripts\run-harness.ps1 opencode` |

固定バージョン、配布先、アーキテクチャ、任意ハーネスの制約は [versions.json](versions.json) に記録しています。DSHは公式の安定版を確認できなかったため、リリース候補を使う任意の比較枠です。各ハーネスのモデルIDや接続先はそれぞれのプロバイダーの仕様に従います。

未対応のキーは、場所とキー名を表示して終了コード2で停止します。

モデルIDは `provider/model` 形式です。APIキーが必要なプロバイダーを自分で選んだ場合は、そのセッションに限り、ラッパーが認識する `DEVTIPS_` 付きの環境変数を使います（例 `DEVTIPS_DEEPSEEK_API_KEY`、`DEVTIPS_OPENROUTER_API_KEY`）。OpenRouter の構成では、`DEVTIPS_OPENROUTER_API_KEY` が空のままだと、モデルを呼び出す前に設定を案内して終了コード2で停止します。保存済みの `--replay` にはキー不要です。オンライン評価では各ケースに必要な資料をプロンプトで渡します。OpenCodeの評価セッションで使えるツールは、そのセッションのプロンプトのコピーを読む機能と、セッション内に閉じた作業メモです。

| ハーネス | 公式配布元 |
| --- | --- |
| OpenCode | [v2.4.5リリース](https://github.com/anomalyco/opencode/releases/tag/v2.4.5)、[無料モデル一覧](https://opencode.ai/docs/console/models/) |
| Pi | [Pi Releases](https://github.com/earendil-works/pi/releases) |
| DeepSeek Harness | [DeepSeek Harness Releases](https://github.com/deepseek-ai/deepseek-harness/releases)、[公式npmパッケージ](https://www.npmjs.com/package/@deepseek-ai/dsh) |
| Hermes | [Hermes Agent Releases](https://github.com/NousResearch/hermes-agent/releases) |

### Hermesをローカルのモデルに接続する

`config/runners.json` でHermesを使う役に `"harness": "hermes"` と `"model": "custom/qwen3.5:9b"` を設定します。以下はOllamaが手元で起動し、`qwen3.5:9b` が導入済みの場合の例です。モデル名と接続先は自分の環境に合わせます。`DEVTIPS_HERMES_BASE_URL` は `custom/` のモデルで使い、HTTPSまたはループバック上のHTTPのベースURLを指定します。URLに認証情報は含めないでください。 [Hermesのプロバイダー設定](https://github.com/NousResearch/hermes-agent/blob/v0.23.6/website/docs/integrations/providers.md)

macOS

```sh
DEVTIPS_HERMES_BASE_URL=http://127.0.0.1:11434/v1 ./eval/run_eval.sh
```

Windows（PowerShell）

```powershell
$env:DEVTIPS_HERMES_BASE_URL = 'http://127.0.0.1:11434/v1'
.\eval\run_eval.ps1
```

## 隔離・評価ログ・データ管理

- 実行ファイル、設定、キャッシュは `.local-env/` に置きます。PATHやXDGの上書きは子プロセスに限定されます。ハーネスの起動は `scripts/run-harness` を使います。OpenCodeには `--standalone` と教材用の権限設定を適用します。
- OpenCodeの教材用ポリシーでは `workspace/`、`config/runners.json`、`logs/` の編集を許可します。`demo/`、スクリプト、設定、リポジトリ外への編集とシェルコマンド・外部送信用ツールは拒否します。ホストOSのアクセス権や、手元のエディター・ターミナルでの操作には、それぞれの権限が適用されます。
- 保護対象への別名経由の書き込みを防ぐため、教材ツリーにシンボリックリンクやハードリンクがある場合は権限付き起動を停止します。
- 各評価で、ケース別の回答、CLIが公開したイベントや標準エラー、採点根拠、改善ヒント、所要時間を `logs/` に記録します。モデルが推論を公開する場合は取得可能なイベントに含まれます。端末の集計には Case / Verdict / Time / Worker / Judge と全体のPASS率を表示します。終了コードは `0` が全件PASS、`1` がケースのFAIL、`2` が設定・実行・評価形式などのエラーです。
- オンライン評価の開始時に導入済みのハーネスを確認します。選んだハーネスが未導入なら、端末に表示されたセットアップコマンドを使います。`AGENTS.md` が欠けている場合は警告を出し、空のルールで評価を続けます。
- 評価役の出力形式や引用に誤りがある場合は、理由を伝えて同じモデルの新規セッションで一度だけ採点を再依頼します。再試行の入出力も `logs/` に保存します。再試行でも原文と一致する引用が必要です。
- `provider.free-limit`（HTTP 429）が出た場合は、無料モデルの利用枠が戻ってからオンライン評価をやり直します。講座中は `--replay` で採点根拠を確認できます。
- **クラウドモデルに渡すのは架空データだけです。** 顧客資料、個人情報、APIキー、認証トークンはリポジトリに入れないでください。ケース、背景資料、ルール、Skill、ログも同じ扱いです。`.local-env/` と実行ログはGitの管理対象外です。
