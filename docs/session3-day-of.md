# 第3回 当日の手順（Mac・Windows）

配布PDF・Word・Markdownの冒頭にある旧コミット `34c8769` と `git pull` は、今夜のセットアップには使いません。以下の固定タグから別フォルダを作ります。第2回の作業は削除・上書きしません。

```text
git clone --branch session-2 --single-branch https://github.com/EngineerCafeJP/devtips-b-rsi-starter.git devtips-session2
git clone --branch session-3 --single-branch https://github.com/EngineerCafeJP/devtips-b-rsi-starter.git devtips-session3
```

必要な回の1行だけ実行します。第3回では `cd devtips-session3`。自分で編集をコミットする場合は `git switch -c my-session3`。第2回のケースを使う場合は架空の内容だけを新しい `workspace/eval/cases/` にコピーし、`.local-env/`・ログイン情報・設定一式は持ち込みません。

## 1. 最初にキー不要の再生、次に隔離導入

| | macOSの通常ターミナル | Windowsの通常PowerShell |
| --- | --- | --- |
| 先に再生 | `./eval/run_eval.sh --demo --replay` | `.\eval\run_eval.ps1 --demo --replay` |
| OpenCodeとPiだけ導入 | `./scripts/setup.sh --skip-workshop --with pi` | `.\scripts\setup.ps1 --skip-workshop --with pi` |
| OpenCodeの版 | `./scripts/run-harness.sh opencode --version` | `.\scripts\run-harness.ps1 opencode --version` |
| Piの版 | `./scripts/run-harness.sh pi --version` | `.\scripts\run-harness.ps1 pi --version` |
| 新規評価 | `./eval/run_eval.sh --demo` | `.\eval\run_eval.ps1 --demo` |

必要なのは Git、Python 3.9 以上、WindowsではPowerShell。PiとOpenCodeにNode.js、Ollama、Hermes、DSHは不要です。セットアップ先はクローン内の `.local-env/`。会社PCのポリシーがスクリプトを拒否する、Pythonがない、配布ファイルを取れない場合は、全体設定を緩めず、講師の収録画面と比較表へ切り替えます。再生もPythonが動く人向けです。

## 2. OpenRouterのキー入力と比較

初回の基準はOpenCode Free。ライブの比較は `config/runners.json` で B＝OpenCode、C＝Pi にし、WorkerのOpenRouterモデルIDとJudgeは揃えます。例は `openrouter/nvidia/nemotron-3.5-lightning:free`。ケース・ルール・採点基準も揃えます。Qwenの低単価構成は講師の参考値で、受講者は支払い不要です。

架空データ専用です。画面共有・録画を止め、自分の使用を許可されたOpenRouterキーを普通のターミナルで非表示入力します。設定ファイル、コマンドの引数やチャットにキーを書きません。

**macOS（標準zsh）**
```zsh
read -rs 'DEVTIPS_OPENROUTER_API_KEY?OpenRouter APIキー: '
export DEVTIPS_OPENROUTER_API_KEY
printf '\n'
```

**Windows（PowerShell）**
```powershell
$masked = Read-Host 'OpenRouter APIキー' -AsSecureString
try { $env:DEVTIPS_OPENROUTER_API_KEY = [Net.NetworkCredential]::new('', $masked).Password }
finally { $masked.Dispose(); Remove-Variable masked }
```

評価したら `unset DEVTIPS_OPENROUTER_API_KEY`（Mac）または `Remove-Item Env:DEVTIPS_OPENROUTER_API_KEY -ErrorAction SilentlyContinue`（Windows）で消すか、ターミナルを閉じます。

OpenCodeの画面でモデルを選びたいだけなら、`./scripts/run-harness.sh opencode --openrouter` または `.\scripts\run-harness.ps1 opencode --openrouter` で起動し、非表示入力の後に `/models` を開きます。古いログインを流用しない別セッションで、評価の `runners.json` には反映されません。`eval/run_openrouter.sh` / `.ps1` は両役を同じOpenCodeモデルに替える第2回の予備手順であり、第3回B/Cの比較には使用しません。

## 3. 止まったときと第4回への持ち帰り

- キー未設定は推論前に終了コード2。401や `User not found` は、通常ターミナルのキー入力とプロバイダーを1回だけ確認。429・タイムアウトが続く場合は、連打せず講師の比較ログとキー不要の再生へ。全員に同じ結果が出る保証はありません。
- Judge側の無料枠が止まった場合、別のJudgeへ黙って切り替えません。承認済みの別Judgeを試すなら、構成を固定し、比較の基準から取り直します。
- 再生は既存のOpenCode Freeの収録です。OpenRouter/Piのライブ比較ではありません。自分で測れなかった行は「未実測」。講師のB/Cの既存ログで比較・決定シートは完成できます。
- 第4回へは `workspace/decision.md` に採用・代替のWorker/JudgeとモデルID、ケースの版、初回 `logs/` の `summary.json` と根拠・改善候補1点を残します。第4回は `workspace/AGENTS.md` または `workspace/skills/domain-check/SKILL.md` のどちらか1点を変え、同じ構成・ケース・採点基準で新規評価して既存PASSが落ちないことを確認します。収録再生ではルール変更の効果は評価できません。

[第3回のWindows詳細](session3-windows.md) · [第3回Windows隔離検証（PowerShell 5.1/7 x64・7 ARM64）](https://github.com/EngineerCafeJP/devtips-b-rsi-starter/actions/runs/49729022775)。隔離検証は固定応答を使い、実キー付きWindows OpenRouterの結果ではありません。
