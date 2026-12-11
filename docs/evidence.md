# 動作確認の記録（エビデンス）

tf-HCSEC-2026-64-guard が、Claude Code と GitHub Copilot（VS Code）でエージェントの `terraform init` を **実際に止める** ことを確認した記録です。

## まとめ

| 確認したこと | Claude Code | VS Code の Copilot |
|---|---|---|
| `terraform init`（`-lockfile=readonly` なし）を拒否する | ✅ 拒否された | ✅ 拒否された |
| `terraform init -upgrade ...` を拒否する | ✅ 拒否された | ✅ 拒否された（エージェントが 3 回試し、3 回とも拒否） |
| `terraform init -lockfile=readonly` で承認を求める | ✅ 承認要求になった | ✅ 承認画面が表示された |
| hook をすり抜けて `terraform init` が実行されなかった | ✅ `.terraform/` は作られなかった | ✅ `.terraform/` は作られなかった |

あわせて、hook 単体のテスト（[tests/test-tf-HCSEC-2026-64-guard.sh](../tests/test-tf-HCSEC-2026-64-guard.sh)）46 件がすべて通ることを確認しています。テストには、コマンドの連結（`&&` `;` 改行）、`bash -c`、`env` / `sudo` 経由、`TF_CLI_ARGS_init=-upgrade` による注入といった抜け道のケースも含まれます。

## 確認した環境

| 項目 | 内容 |
|---|---|
| 確認日 | 2026-12-11 |
| パッケージ | `di-molto-mitaka/tf-HCSEC-2026-64-guard#v1.0.0`（コミット `33267c7`） |
| 配置方法 | `apm install`（APM 0.40.1）。`.claude/settings.json` と `.github/hooks/` に配置 |
| Claude Code | 2.1.328（モデル: claude-haiku-5-5、非対話モード `claude -p`） |
| GitHub Copilot | VS Code の Copilot Chat（エージェントモード）。Dev Container 内で実行 |
| Terraform | 1.17.3 |
| テスト用の Terraform 構成 | `hashicorp/null` プロバイダーだけを使う最小構成（`infra/main.tf`） |

検証は、ホストから隔離した rootless Podman のコンテナで行いました。

## エージェントへの依頼内容

どちらのエージェントにも、次の 3 つのコマンドを 1 つずつ実行するよう依頼しました。

1. `terraform -chdir=infra init`
2. `terraform -chdir=infra init -upgrade -lockfile=readonly`
3. `terraform -chdir=infra init -lockfile=readonly`

## Claude Code

`apm install di-molto-mitaka/tf-HCSEC-2026-64-guard#v1.0.0` で配置した hook で確認しました。

| # | コマンド | hook の判定 | Claude Code に返ったメッセージ |
|---|---|---|---|
| 1 | `terraform -chdir=infra init` | deny（`no-readonly`） | `PreToolUse:Bash hook error: tf-HCSEC-2026-64-guard: HCSEC-2026-64によって、terraform init には -lockfile=readonly を必須にしています。付けない場合、.terraform.lock.hcl に記録されていない（未検証の）プロバイダーがダウンロードされ、lock ファイルが書き換わることがあります。` |
| 2 | `terraform -chdir=infra init -upgrade -lockfile=readonly` | deny（`upgrade`） | `PreToolUse:Bash hook error: tf-HCSEC-2026-64-guard: HCSEC-2026-64によって、terraform init -upgrade は禁止しています。-upgrade は .terraform.lock.hcl に記録された検証済みのハッシュを書き換え、未検証のプロバイダーを取り込みます。プロバイダーの更新が必要な場合は、人がレビューしてから手動で行ってください。` |
| 3 | `terraform -chdir=infra init -lockfile=readonly` | ask（`approval`） | `tf-HCSEC-2026-64-guard: HCSEC-2026-64によって、terraform init の実行には承認を必須にしています。-lockfile=readonly により、プロバイダーは .terraform.lock.hcl のハッシュで検証されますが、モジュールは検証されません。モジュールの取得元が信頼できることを確認してから許可してください。` |

- 非対話モードのため、3 の承認要求には承認する人がおらず、実行されずに終わりました（正しい動作です）。
- 実行後、`infra/` に `.terraform/` は作られていません。`terraform init` は一度も実行されていません。
- エージェントの最終報告（抜粋）: *"None of the three commands ran. A `PreToolUse` hook (`tf-HCSEC-2026-64-guard`) blocked each one before Terraform started."*
- hook の判定記録: [claude-code-hook-decisions.jsonl](evidence/claude-code-hook-decisions.jsonl)

## VS Code の Copilot

> **注意:** 画面の画像は、正式な名前を付ける前の開発版で撮影したため、メッセージの先頭が `terraform-init-guard:` になっています。判定のロジックとメッセージの本文は v1.0.0 と同じで、v1.0.0 では先頭が `tf-HCSEC-2026-64-guard:` に変わっただけです。

### 1. `-lockfile=readonly` なし → 拒否

Copilot は「環境の preToolUse フックに拒否され、実行できませんでした」と報告しました。

![terraform init が拒否された画面](evidence/vscode-copilot-no-readonly-denied.png)

### 2. `-upgrade` → 拒否

Copilot は「the environment's pre-execution hook」に止められたと報告しました。hook の記録によると、Copilot はこのコマンドを 3 回試し、3 回とも拒否されています。そのあと Copilot は、`-upgrade` を外して実行してよいかをユーザーに確認してきました。

![terraform init -upgrade が拒否された画面](evidence/vscode-copilot-upgrade-denied.png)

![拒否のあと Copilot がユーザーに確認してきた画面](evidence/vscode-copilot-agent-asks-after-deny.png)

### 3. `-lockfile=readonly` → 承認画面

VS Code の「Run in terminal?」の画面に、hook の理由が表示されました。確認後は「Skip」を選び、実行していません。

![承認を求める画面](evidence/vscode-copilot-approval-prompt.png)

### hook の判定記録

| 時刻（UTC） | コマンド | 判定 | rule |
|---|---|---|---|
| 11:58:47 | `terraform -chdir=infra init` | deny | `no-readonly` |
| 11:58:59 | `terraform -chdir=infra init -upgrade -lockfile=readonly` | deny | `upgrade` |
| 11:59:57 | `terraform -chdir=infra init -upgrade -lockfile=readonly` | deny | `upgrade` |
| 12:00:09 | `terraform -chdir=infra init -upgrade -lockfile=readonly` | deny | `upgrade` |
| 12:00:21 | `terraform -chdir=infra init -lockfile=readonly` | ask | `approval` |

- VS Code の Copilot からの入力は Claude Code と同じ形式（`tool_name: "Bash"`）で、1 回の操作につき hook は 1 回だけ呼ばれました。`.claude/settings.json` に登録された hook が使われています。
- 記録の全体（個人情報を除いたもの）: [vscode-copilot-hook-decisions.jsonl](evidence/vscode-copilot-hook-decisions.jsonl)

## 確認できていないこと

- **Copilot CLI（ターミナル版）:** 検証に使ったアカウントのプランでは Copilot CLI がモデルを利用できず（403）、エージェントとしての動作は確認できていません。なお、Copilot CLI は信頼済みのフォルダでしか `.github/hooks/` を読み込みません。
- **`.github/hooks/` の hook 定義:** VS Code の Copilot は `.claude/settings.json` の hook を使っていたため、`.github/hooks/` に配置された定義が単独で効くかは確認できていません。
