#!/usr/bin/env bash
# tf-HCSEC-2026-64-guard の単体テスト: ./packages/tf-HCSEC-2026-64-guard/tests/test-tf-HCSEC-2026-64-guard.sh
set -u
hook="$(cd "$(dirname "$0")/.." && pwd)/.apm/hooks/scripts/tf-HCSEC-2026-64-guard.py"
export TF_HCSEC_2026_64_GUARD_LOG_DIR="${TMPDIR:-/tmp}/tf-HCSEC-2026-64-guard-test-logs"
pass=0; fail=0

run() { # expect(allow|ask|deny) json label
  out="$(printf '%s' "$2" | "$hook" 2>/dev/null)"; code=$?
  got=allow
  if [[ $code -eq 2 ]]; then got=deny
  elif [[ $code -ne 0 ]]; then got="error$code"
  elif [[ -n $out ]]; then got="$(jq -r '.hookSpecificOutput.permissionDecision // .permissionDecision' <<<"$out")"; fi
  if [[ $got == "$1" ]]; then pass=$((pass+1)); printf 'ok   %-5s %s\n' "$got" "$3"
  else fail=$((fail+1)); printf 'FAIL %-5s (want %s) %s\n' "$got" "$1" "$3"; fi
}
c() { run "$1" "$(jq -nc --arg c "$2" '{tool_name:"Bash",tool_input:{command:$c}}')" "claude: $2"; }

# 要件
c deny  'terraform init'
c deny  'terraform init -upgrade'
c deny  'terraform init -lockfile=readonly -upgrade'
c ask   'terraform init -lockfile=readonly'
# 書き方のゆれ
c ask   'terraform init --lockfile=readonly'
c ask   'terraform init -lockfile readonly'
c ask   'terraform -chdir=infra init -lockfile=readonly -input=false'
c deny  'terraform -chdir=infra init'
c deny  'terraform init --upgrade -lockfile=readonly'
c deny  'terraform init -upgrade=true -lockfile=readonly'
c ask   'terraform init -upgrade=false -lockfile=readonly'
c deny  '/usr/bin/terraform init'
c deny  'tofu init'
# 抜け道
c deny  'terraform init -lockfile=readonly && terraform init -upgrade'
c deny  'echo -lockfile=readonly; terraform init'
c deny  'TF_CLI_ARGS_init=-upgrade terraform init -lockfile=readonly'
c deny  'export TF_CLI_ARGS="-upgrade"'
c deny  'env FOO=1 terraform init'
c deny  'sudo terraform init'
c deny  'bash -c "cd infra && terraform init"'
c deny  "sh -lc 'terraform init -upgrade -lockfile=readonly'"
c deny  'cd infra
terraform init'
c deny  '(cd infra; terraform init)'
c deny  'terraform init "unclosed'
c ask   'cd infra && terraform init -lockfile=readonly'
c ask   'bash -c "terraform init -lockfile=readonly"'
# 関係ないもの
c allow 'terraform plan'
c allow 'terraform fmt -recursive'
c allow 'echo "terraform init"'
c allow 'grep -r "terraform init" docs/'
run allow '{"tool_name":"Write","tool_input":{"content":"terraform init"}}' 'claude: Write ツールは対象外'
# Copilot 形式
run deny  '{"toolName":"bash","toolArgs":"{\"command\":\"terraform init\"}"}' 'copilot: toolArgs が文字列'
run deny  '{"toolName":"bash","toolArgs":{"command":"terraform init -upgrade -lockfile=readonly"}}' 'copilot: -upgrade'
run ask   '{"toolName":"bash","toolArgs":{"command":"terraform init -lockfile=readonly"}}' 'copilot: readonly'
run deny  '{"toolName":"run_in_terminal","toolArgs":{"cmdline":"terraform init"}}' 'copilot: 未知のキー名'
run deny  'not json' '入力が JSON でない'
# 出力形式の確認
out=$(printf '%s' '{"tool_name":"Bash","tool_input":{"command":"terraform init -lockfile=readonly"}}' | "$hook")
[[ $(jq -r .hookSpecificOutput.hookEventName <<<"$out") == PreToolUse ]] && { pass=$((pass+1)); echo "ok   Claude 形式で ask を返す"; } || { fail=$((fail+1)); echo "FAIL Claude 形式: $out"; }
out=$(printf '%s' '{"toolName":"bash","toolArgs":{"command":"terraform init -lockfile=readonly"}}' | "$hook")
[[ $(jq -r .permissionDecision <<<"$out") == ask ]] && { pass=$((pass+1)); echo "ok   Copilot 形式で ask を返す"; } || { fail=$((fail+1)); echo "FAIL Copilot 形式: $out"; }

# 理由の文面と rule（ログ）の確認
rule_of() { printf '%s' "$1" | TF_HCSEC_2026_64_GUARD_LOG_DIR="$TF_HCSEC_2026_64_GUARD_LOG_DIR/rule" "$hook" >/dev/null 2>&1; tail -1 "$TF_HCSEC_2026_64_GUARD_LOG_DIR/rule/tf-HCSEC-2026-64-guard.log" | jq -r .rule; }
r() { # expected-rule command
  got="$(rule_of "$(jq -nc --arg c "$2" '{tool_name:"Bash",tool_input:{command:$c}}')")"
  if [[ $got == "$1" ]]; then pass=$((pass+1)); printf 'ok   rule=%-12s %s\n' "$got" "$2"
  else fail=$((fail+1)); printf 'FAIL rule=%-12s (want %s) %s\n' "$got" "$1" "$2"; fi
}
r upgrade     'terraform init -upgrade'
r no-readonly 'terraform init'
r approval    'terraform init -lockfile=readonly'
r tf-cli-args 'TF_CLI_ARGS_init=-upgrade terraform init -lockfile=readonly'
for c in 'terraform init -upgrade' 'terraform init' 'terraform init -lockfile=readonly' 'TF_CLI_ARGS=-upgrade terraform init'; do
  msg="$(jq -nc --arg c "$c" '{tool_name:"Bash",tool_input:{command:$c}}' | "$hook" 2>/dev/null | jq -r .hookSpecificOutput.permissionDecisionReason)"
  if [[ $msg == *"HCSEC-2026-64によって"* ]]; then pass=$((pass+1)); echo "ok   理由に HCSEC-2026-64 の記載がある: $c"
  else fail=$((fail+1)); echo "FAIL 理由の文面: $c -> $msg"; fi
done

echo "pass=$pass fail=$fail"
[[ $fail -eq 0 ]]
