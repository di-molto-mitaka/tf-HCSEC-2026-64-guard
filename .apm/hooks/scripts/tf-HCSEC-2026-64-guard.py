#!/usr/bin/env python3
"""PreToolUse hook: `terraform init` の実行条件を強制する（tf-HCSEC-2026-64-guard）

ルール（terraform init の呼び出しごとに判定）:
  1. -upgrade が付いている                → 拒否         rule=upgrade
  2. -lockfile=readonly が付いていない     → 拒否         rule=no-readonly
  3. -lockfile=readonly が付いている       → 承認を求める rule=approval
  目的: HCSEC-2026-64 への対策。
        .terraform.lock.hcl に記録された検証済みのハッシュ以外のプロバイダーを使わせない。
  補強: TF_CLI_ARGS / TF_CLI_ARGS_init でオプションを注入する書き方 → 拒否 rule=tf-cli-args
        （`TF_CLI_ARGS_init=-upgrade terraform init -lockfile=readonly` で 1 を回避できるため）
        `bash -c '...'` などの中身も再帰的に判定する

証跡: 判定のたびに $TF_HCSEC_2026_64_GUARD_LOG_DIR（既定: <プロジェクト>/.hook-logs）/tf-HCSEC-2026-64-guard.log に
      {"time", "decision", "rule", "reason", "agent", "input"} を 1 行の JSON で追記する

対応する入力形式:
  Claude Code / VS Code(PascalCase): {"tool_name": "Bash", "tool_input": {"command": "..."}}
  Copilot(camelCase):                {"toolName": "bash", "toolArgs": {...} または JSON 文字列}

出力:
  拒否: exit 2（Claude Code・Copilot とも「拒否」として扱う）+ stderr に理由
  承認要求: exit 0 + stdout に JSON
    Claude Code 形式の入力 -> {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "ask", ...}}
    Copilot 形式の入力     -> {"permissionDecision": "ask", ...}
"""
import datetime
import json
import os
import re
import shlex
import sys

SHELL_TOOLS = re.compile(r"bash|shell|powershell|terminal|execute", re.I)
OPERATORS = {";", "&&", "||", "|", "&", "|&", "(", ")", "\n"}
WRAPPERS = {"env", "sudo", "command", "exec", "time", "nohup", "nice", "builtin"}
SHELLS = {"bash", "sh", "zsh", "dash"}
TERRAFORM = {"terraform", "tofu"}
ASSIGN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
TF_CLI_ARGS = re.compile(r"\bTF_CLI_ARGS(_init)?\b")


CLAUDE_FORMAT = True  # main() で入力形式に合わせて設定


def decision_json(decision: str, reason: str) -> str:
    if CLAUDE_FORMAT:
        body = {"hookSpecificOutput": {"hookEventName": "PreToolUse",
                                       "permissionDecision": decision,
                                       "permissionDecisionReason": reason}}
    else:
        body = {"permissionDecision": decision, "permissionDecisionReason": reason}
    return json.dumps(body, ensure_ascii=False)


# 対策のきっかけ。メッセージの先頭に付ける（文言を変えるときはここだけ直す）
INCIDENT = "HCSEC-2026-64によって"

MESSAGES = {
    "upgrade": (f"{INCIDENT}、terraform init -upgrade は禁止しています。"
                "-upgrade は .terraform.lock.hcl に記録された検証済みのハッシュを書き換え、未検証のプロバイダーを取り込みます。"
                "プロバイダーの更新が必要な場合は、人がレビューしてから手動で行ってください。"),
    "no-readonly": (f"{INCIDENT}、terraform init には -lockfile=readonly を必須にしています。"
                    "付けない場合、.terraform.lock.hcl に記録されていない（未検証の）プロバイダーがダウンロードされ、lock ファイルが書き換わることがあります。"),
    "approval": (f"{INCIDENT}、terraform init の実行には承認を必須にしています。"
                 "-lockfile=readonly により、プロバイダーは .terraform.lock.hcl のハッシュで検証されますが、モジュールは検証されません。"
                 "モジュールの取得元が信頼できることを確認してから許可してください。"),
    "tf-cli-args": (f"{INCIDENT}、TF_CLI_ARGS / TF_CLI_ARGS_init は使用禁止にしています。"
                    "これらの環境変数で -upgrade などのオプションを注入すると、lock ファイルの保護を回避できてしまうためです。"),
}


def deny(reason: str, rule: str = "other") -> None:
    reason = f"tf-HCSEC-2026-64-guard: {MESSAGES.get(rule, reason)}"
    record("deny", reason, rule)
    print(reason, file=sys.stderr)
    print(decision_json("deny", reason))
    sys.exit(2)


class NeedsApproval(Exception):
    pass


RAW_INPUT = ""  # main() で設定


def record(decision: str, reason: str = "", rule: str = "") -> None:
    """判定結果を JSON Lines で記録する（証跡用）。書けなくても判定には影響させない。"""
    log_dir = os.environ.get("TF_HCSEC_2026_64_GUARD_LOG_DIR") or os.path.join(
        os.environ.get("CLAUDE_PROJECT_DIR", os.getcwd()), ".hook-logs")
    try:
        event = json.loads(RAW_INPUT)
    except ValueError:
        event = RAW_INPUT
    line = {"time": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
            "decision": decision, "rule": rule, "reason": reason,
            "agent": "claude-format" if CLAUDE_FORMAT else "copilot-format",
            "input": event}
    try:
        os.makedirs(log_dir, exist_ok=True)
        with open(os.path.join(log_dir, "tf-HCSEC-2026-64-guard.log"), "a", encoding="utf-8") as f:
            f.write(json.dumps(line, ensure_ascii=False) + "\n")
    except OSError:
        pass


def command_texts(event: dict) -> list[str]:
    args = event.get("tool_input", event.get("toolArgs", {}))
    if isinstance(args, str):
        try:
            args = json.loads(args)
        except ValueError:
            return [args]
    if isinstance(args, dict):
        for key in ("command", "cmd", "script"):
            if isinstance(args.get(key), str):
                return [args[key]]
    # キー名が不明な場合は全文字列を対象にする（安全側）
    out: list[str] = []

    def walk(v):
        if isinstance(v, str):
            out.append(v)
        elif isinstance(v, dict):
            for x in v.values():
                walk(x)
        elif isinstance(v, list):
            for x in v:
                walk(x)

    walk(args)
    return out


def tokenize(cmd: str) -> list[str]:
    lex = shlex.shlex(cmd.replace("\n", " ; "), posix=True, punctuation_chars=";&|()")
    lex.whitespace_split = True
    lex.commenters = ""
    return list(lex)


def segments(tokens: list[str]):
    seg: list[str] = []
    for t in tokens:
        if t in OPERATORS or set(t) <= set(";&|()"):
            if seg:
                yield seg
            seg = []
        else:
            seg.append(t)
    if seg:
        yield seg


def check_init_flags(args: list[str]) -> None:
    readonly = False
    for i, a in enumerate(args):
        m = re.fullmatch(r"--?([A-Za-z-]+)(?:=(.*))?", a)
        if not m:
            continue
        name, value = m.group(1), m.group(2)
        if name == "upgrade" and (value is None or value.lower() in ("true", "1", "t")):
            deny("", "upgrade")
        if name == "lockfile":
            if value is None and i + 1 < len(args):
                value = args[i + 1]
            if value == "readonly":
                readonly = True
    if not readonly:
        deny("", "no-readonly")
    raise NeedsApproval()


def check(cmd: str, depth: int = 0) -> bool:
    """拒否なら deny() で終了。承認が必要な terraform init があれば True を返す。"""
    needs_approval = False
    if depth > 5:
        deny("シェルの入れ子が深すぎて判定できないため、安全のため拒否しました。", "too-deep")
    if TF_CLI_ARGS.search(cmd):
        deny("", "tf-cli-args")
    try:
        tokens = tokenize(cmd)
    except ValueError:
        # クォートが閉じていないなど。terraform init らしき文字列があれば安全側で拒否
        if re.search(r"terraform|tofu", cmd) and "init" in cmd:
            deny("コマンドを解析できない（クォートの閉じ忘れなど）ため、安全のため拒否しました。", "unparsable")
        return False

    for seg in segments(tokens):
        i = 0
        while i < len(seg) and (ASSIGN.match(seg[i]) or os.path.basename(seg[i]) in WRAPPERS
                                or (seg[i].startswith("-") and i > 0)):
            i += 1
        if i >= len(seg):
            continue
        prog, rest = os.path.basename(seg[i]), seg[i + 1:]

        if prog in SHELLS:
            for j, a in enumerate(rest):
                if re.fullmatch(r"-[a-z]*c[a-z]*", a) and j + 1 < len(rest):
                    needs_approval |= check(rest[j + 1], depth + 1)
                    break
            continue

        if prog in TERRAFORM:
            # グローバルオプション（-chdir=... など）を飛ばしてサブコマンドを探す
            k = 0
            while k < len(rest) and rest[k].startswith("-"):
                k += 1
            if k < len(rest) and rest[k] == "init":
                try:
                    check_init_flags(rest[k + 1:])
                except NeedsApproval:
                    needs_approval = True
    return needs_approval


def main() -> None:
    global CLAUDE_FORMAT, RAW_INPUT
    raw = sys.stdin.read()
    RAW_INPUT = raw
    try:
        event = json.loads(raw)
    except ValueError:
        deny("hook の入力を JSON として解析できないため、安全のため拒否しました。", "bad-input")
    CLAUDE_FORMAT = "toolName" not in event and "toolArgs" not in event
    tool = event.get("tool_name") or event.get("toolName") or ""
    if not SHELL_TOOLS.search(tool):
        record("skip", f"シェル以外のツール: {tool}", "not-shell")
        sys.exit(0)
    needs_approval = False
    for text in command_texts(event):
        needs_approval |= check(text)
    if needs_approval:
        reason = f"tf-HCSEC-2026-64-guard: {MESSAGES['approval']}"
        record("ask", reason, "approval")
        print(decision_json("ask", reason))
    else:
        record("allow")
    sys.exit(0)


if __name__ == "__main__":
    main()
