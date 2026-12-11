# tf-HCSEC-2026-64-guard

Claude Code と GitHub Copilot（VS Code）で、エージェントによる `terraform init` を制御する PreToolUse hook です。HCSEC-2026-64 への対策として作りました。[APM（Agent Package Manager）](https://github.com/microsoft/apm) のパッケージとして配布しています。

A PreToolUse hook for Claude Code and GitHub Copilot that guards `terraform init` run by AI agents (HCSEC-2026-64). Distributed as an APM package.

## 判定ルール

エージェントがシェル（Claude Code の `Bash`、Copilot の terminal ツール）で `terraform init` を実行しようとすると、実行前に判定します。

| コマンド | 結果 |
|---|---|
| `terraform init -upgrade ...` | 拒否 |
| `terraform init`（`-lockfile=readonly` なし） | 拒否 |
| `terraform init -lockfile=readonly` | ユーザーに承認を求める |
| `TF_CLI_ARGS` / `TF_CLI_ARGS_init` を含むコマンド | 拒否 |
| それ以外（`terraform plan` など） | 何もしない |

- `.terraform.lock.hcl` に記録された検証済みのハッシュ以外のプロバイダーを使わせません。
- 拒否・承認要求のメッセージは「HCSEC-2026-64によって、...」で始まり、エージェントとユーザーの画面に表示されます。
- `&&` `;` 改行でつないだコマンド、`bash -c '...'`、`env` / `sudo` 経由、`terraform -chdir=DIR init` も、terraform の呼び出しを 1 つずつ判定します。
- 動作確認済みの環境: Claude Code、VS Code の GitHub Copilot（エージェントモード）。実際に止まることを確認した記録は [docs/evidence.md](docs/evidence.md) にあります。

## インストール

前提: Python 3.9 以上、[APM](https://github.com/microsoft/apm)

プロジェクトのルートで:

```bash
apm install di-molto-mitaka/tf-HCSEC-2026-64-guard#v1.0.0
```

または `apm.yml` に追加して `apm install`:

```yaml
targets: [claude, copilot]
dependencies:
  apm:
    - di-molto-mitaka/tf-HCSEC-2026-64-guard#v1.0.0
```

配置されるもの:

- Claude Code: `.claude/settings.json` に hook を登録し、スクリプトを `.claude/hooks/tf-HCSEC-2026-64-guard/` に配置
- GitHub Copilot: `.github/hooks/` に hook 定義とスクリプトを配置

インストール後は、Claude Code を再起動してください。VS Code の Copilot は `.claude/settings.json` の hook も読み込みます（ユーザー設定の `chat.useHooks` が `false` でないこと）。

## 使う前に

- **lock ファイルをコミットしておく。** `.terraform.lock.hcl` がないと、`-lockfile=readonly` 付きの `terraform init` は必ず失敗します。一度だけ人が通常の `terraform init` を実行して作成し、コミットしてください。
- hook のログが `.hook-logs/` に作られるので、`.gitignore` に追加してください。

## ログ

判定のたびに、日時・判定（deny / ask / allow / skip）・rule・理由・hook の入力を、`.hook-logs/tf-HCSEC-2026-64-guard.log` に 1 行の JSON で記録します。記録先は環境変数 `TF_HCSEC_2026_64_GUARD_LOG_DIR` で変えられます。

## 既知の限界

- シェルスクリプト、Makefile、タスクランナーの中で実行される `terraform init` は検出できません。hook はガードレールであって、セキュリティ境界ではありません。
- 非対話モード（`claude -p` など）では、承認する人がいないため、承認要求は拒否と同じ結果になります。
- Copilot CLI（ターミナル版）は、信頼済みのフォルダでしか `.github/hooks/` を読み込みません。

## テスト

```bash
./tests/test-tf-HCSEC-2026-64-guard.sh
```

`jq` が必要です。

## ライセンス

MIT
