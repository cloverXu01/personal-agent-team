"""Interactive setup in the standalone installation; never called by the bot."""
import argparse
import os
import re
import subprocess
import sys
import tempfile

import team
from . import feishu

ROOT = team.ROOT.parent


def environment():
    state = ROOT / "picode-state"
    return {
        "PATH": str(ROOT / "node/bin") + ":/usr/bin:/bin",
        "LANG": "C.UTF-8",
        "TERM": os.environ.get("TERM", "xterm"),
        "PICODE_HOME": str(state),
        "PICODE_CONFIG_HOME": str(state),
        "PICODE_CONFIG_DIR": str(state),
        "PICODE_CODE_CACHE_DIR": str(state / "cache"),
        "XDG_CONFIG_HOME": str(state / "xdg"),
        "XDG_CACHE_HOME": str(state / "cache"),
        "XDG_DATA_HOME": str(state / "data"),
        "LARKSUITE_CLI_CONFIG_DIR": str(ROOT / "registration"),
        "LARKSUITE_CLI_NO_UPDATE_NOTIFIER": "1",
        "LARKSUITE_CLI_NO_SKILLS_NOTIFIER": "1",
    }


def check_model(executable, cwd):
    meta, question = team.route("@助理 仅返回 11 加 8 的阿拉伯数字结果，不要解释。")
    assert meta["agent"] == "picode"
    model = (team.ROOT / ".local/model-name").read_text().strip()
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:/-]{0,127}", model):
        sys.exit("请指定已获授权的模型名。")
    cmd = [executable, "--model", model, "--fallback", "off",
           "--tools", "", "--strict-mcp-config", "--mcp-config", '{"mcpServers":{}}',
           "--output-format", "text", "--max-turns", "2", "-p", team.prompt_for(meta, question)]
    result = subprocess.run(cmd, cwd=cwd, env=environment(), stdin=subprocess.DEVNULL,
                            capture_output=True, timeout=90)
    if result.returncode or result.stdout.strip() != b"19":
        sys.exit("合成题未通过，请在独立配置中检查登录、模型权限与网络。")
    print("助理合成题通过。")


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["new-app", "model-setup", "model-check"])
    action = parser.parse_args().action
    cli = ROOT / "picode/bin/picode"
    with tempfile.TemporaryDirectory(dir=ROOT) as tmp:
        if action == "model-check":
            return check_model(cli, tmp)
        if not sys.stdin.isatty() or not sys.stderr.isatty():
            sys.exit("需本人在私有交互终端操作。")
        if action == "new-app":
            if feishu.CONFIG.exists() or (ROOT / "registration/config.json").exists():
                sys.exit("已有配置，停止创建。")
            cmd = [ROOT / "lark-cli", "config", "init", "--new", "--brand", "feishu",
                   "--name", "personal-team-standalone", "--lang", "zh"]
        else:
            cmd = [cli, "setup"]
        sys.exit(subprocess.run(cmd, cwd=tmp, env=environment()).returncode)


if __name__ == "__main__":
    try:
        main()
    except (OSError, subprocess.TimeoutExpired):
        sys.exit("未安装对应工具或调用超时。")
