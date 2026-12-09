# 第3回：Windowsでモデルとハーネスを比較する

**OpenCodeとPiの組み合わせなら、Node.jsやローカルLLMは不要です。** Git、Python、PowerShellを用意してください。追加ハーネスは必要になったものだけ入れます。DSHとHermesは発展課題です。全ハーネスを入れる場合に限り、Windowsでは `--with 'pi,dsh,hermes'` と引用符で囲みます。

## 1. まずOpenCodeで同じ3ケースを動かす

新しい教材クローンのルートから実行します。Windows x64はPowerShell 5.1・7、ARM64はPowerShell 7を検証対象にしています。端末の組織ポリシーでスクリプトが拒否される場合、ポリシーを回避せず、講師デモで続けてください。`--skip-workshop` は第1回のフォルダを残します。

```powershell
.\scripts\setup.ps1 --skip-workshop --with pi
.\scripts\run-harness.ps1 opencode --version
.\scripts\run-harness.ps1 pi --version
.\eval\run_eval.ps1 --demo
```

`config/runners.json` の初期設定は両役とも OpenCode Free です。無料枠や回線の影響を受けるため、比較は結果の保証ではありません。止まった場合は `.\eval\run_eval.ps1 --demo --replay` で収録済みの採点を確認できます。再生はモデルによる新しい評価ではありません。

全構成で同じFree評価役を使うと、評価役の429で比較全体が止まります。その場では収録再生に切り替え、ライブの比較欄には「未実測」と記録します。別の評価役を使う場合は、授業で利用を許可され、接続を別途確認済みのOpenRouterモデルを明示して選び、新しい基準実行を取ります。その評価役を新しい比較表の全行で固定します。勝手なモデル変更や、承認のない課金は行いません。

## 2. 同じOpenRouterモデルのまま実行役を入れ替える

**架空のケースだけを使用してください。** APIキーは自分で取得し、所属先のルールに従って扱います。指定モデルの利用可否・料金・上限を OpenRouter で確認してください。無料モデルでもOpenRouterのAPIキーが必要です。共有PCならキーを入れず、収録再生や講師デモを使います。

PowerShellの現在のプロセスにだけ、キーを見えない入力で設定します。キーはコマンド引数、履歴、教材ファイル、ログに書かないでください。

```powershell
$hidden = Read-Host 'OpenRouter APIキー' -AsSecureString
$ptr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($hidden)
try {
    $env:DEVTIPS_OPENROUTER_API_KEY = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($ptr)
} finally {
    [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($ptr)
    $hidden.Dispose()
}
```

`config/runners.json` の `worker` の `model` を `openrouter/<提供元>/<モデルID>` に変更し、まず `harness` を `opencode` にします。次に**同じモデルIDのまま** `worker.harness` だけを `pi` に変更します。どちらも `judge` は初期のOpenCode Free、同じ `--demo` で実行します。各結果のPASS、FAIL、ERROR、所要時間を別々に記録します。Windowsの検証では固定応答のローカル接続でネイティブ起動を確かめています。認証付きOpenRouterへの接続と同じ採点結果は未実測です。OpenRouterモデルが一覧に出ない場合は、別モデルで得た値を比較表に混ぜず「未実測」と記録します。

```powershell
.\eval\run_eval.ps1 --demo
# worker.harness だけを変更してもう一度実行
.\eval\run_eval.ps1 --demo
Remove-Item Env:DEVTIPS_OPENROUTER_API_KEY -ErrorAction SilentlyContinue
```

作業を途中でやめた場合も、キーを消すかPowerShellを閉じます。ローカルの `timeout_seconds` は金額や生成量の上限ではありません。課金モデルで上限を管理する場合は、OpenRouter側のキー制限と、対応するハーネスの出力上限を事前に確認します。標準の `openrouter/...` をPiで評価するときは毎回空の専用プロファイルを使い、以前のログインや `models.json` は引き継ぎません。独自設定を意図して使う場合は組み込みの `openrouter` と異なるプロバイダー名で定義し、接続先と上限を別途確認してください。Macで計測したPi/Qwenの上限付き構成はカスタムPiプロバイダー設定を使用しており、上記の素の設定とは別です。

## 3. エラーは採点のFAILと区別する

| 表示 | 確認すること |
| --- | --- |
| JSONの構文エラー / `modell` など未知キー | `config/runners.json` の該当箇所を修正。評価開始前の終了コード2。 |
| `DEVTIPS_OPENROUTER_API_KEY` | キーなしでOpenRouterを選択。評価開始前の終了コード2。 |
| HTTP 401 / 429 / 経路なし | キー・無料枠・モデルID／経路を確認。実行エラーをモデル品質のFAILに数えない。 |
| タイムアウト | 他ケースの結果と `logs/` 内の `summary.json` を確認。終了処理は待ち続けず、取得できたログを残す。 |
| モデルの出力が上限を超過 | 標準出力・標準エラーは各8 MiBが上限。途中までの出力をPASSにせず、実行エラーとして記録する。 |

OpenCodeの評価セッションは専用の読み取りとタスク管理だけを許可します。OS全体のサンドボックスではなく、参加者がエディターやターミナルで行う手作業には適用されません。
