#!/usr/bin/env python3
"""Point the OpenAgents Launcher's local agents at the daometa hub on 8400.

Cross-platform reference implementation; seed_openagents_8400.ps1 is the same
logic in PowerShell for Windows. Both write the only surface the launcher
reads for local agents:

    <home>/.openagents/env/<type>.env      (KEY=value, one per line)

Why that file is enough
-----------------------
`agent-launcher/src/env.js` loads `<type>.env`, then maps the generic LLM_*
names onto provider names through the registry's resolve_env rules, then hands
the result to the agent process. For type `deepseek` (which is DeepSeek Harness
run headless from a private DSH_HOME) a base URL whose path ends in a version
segment such as `/v1` is classified `openai` by classifyDshEndpoint(), so the
adapter writes its own cordis.patch.yml with:

    - id: llm-pi-ai
      config:
        providers:
          openai-gateway:
            api: openai-completions
            baseURL: "http://127.0.0.1:8400/v1"
            apiKeyEnv: DEEPSEEK_API_KEY
            models: [{ id: "ark/doubao-seed-2-1-turbo-260628" }]

Nothing inside the Electron shell is patched.

The model id must keep its hub route prefix (ark/ pro/ ds/ kimi/ glm/ local/),
otherwise the hub falls through to its default route (the local 1.5B model).

Usage
-----
    python3 apply_openagents_env.py                     # write deepseek/openocode/codex
    python3 apply_openagents_env.py --model pro/doubao-seed-2-1-pro-260915
    python3 apply_openagents_env.py --home /tmp/fakehome --dry-run
"""
import argparse
import datetime
import os
import pathlib
import sys
import urllib.request

DEFAULT_HUB = "http://127.0.0.1:8400/v1"
DEFAULT_MODEL = "ark/doubao-seed-2-1-turbo-260628"
DEFAULT_KEY = "hub-local-8400"


def agent_vars(agent, hub, model, key):
    if agent == "deepseek":
        return {
            "DEEPSEEK_API_KEY": key,
            "DEEPSEEK_BASE_URL": hub,
            "DEEPSEEK_MODEL": model,
        }
    if agent == "opencode":
        # LLM_* is the generic trio; OPENAI_* is what the CLI reads.
        return {
            "LLM_API_KEY": key,
            "LLM_BASE_URL": hub,
            "LLM_MODEL": model,
            "OPENAI_API_KEY": key,
            "OPENAI_BASE_URL": hub,
            "OPENCODE_MODEL": model,
        }
    if agent == "codex":
        return {
            "LLM_API_KEY": key,
            "LLM_BASE_URL": hub,
            "LLM_MODEL": model,
            "OPENAI_API_KEY": key,
            "OPENAI_BASE_URL": hub,
            "CODEX_MODEL": model,
        }
    return {"LLM_API_KEY": key, "LLM_BASE_URL": hub, "LLM_MODEL": model}


def merge_env(path: pathlib.Path, vars_: dict, dry_run=False):
    kept, lines = 0, []
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            t = line.strip()
            if not t or t.startswith("#") or "=" not in t:
                lines.append(line)
                continue
            k = t.split("=", 1)[0].strip()
            if k in vars_:
                continue          # rewritten below, keep the new value only
            lines.append(line)
            kept += 1
        if not dry_run:
            stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
            path.with_name(path.name + ".bak-" + stamp).write_text(
                path.read_text(encoding="utf-8"), encoding="utf-8")
    for k, v in vars_.items():
        if v != "":
            lines.append(f"{k}={v}")
    text = "\n".join(lines) + "\n"
    if not dry_run:
        path.write_text(text, encoding="utf-8")
    return kept, text


def probe(hub):
    url = hub.rstrip("/") + "/models"
    try:
        with urllib.request.urlopen(url, timeout=6) as r:
            return f"[ok]   hub probe {url} -> {r.status}"
    except Exception as e:                                    # noqa: BLE001
        return f"[warn] hub probe failed: {e} (start it: I:\\AI\\tokenhub\\hub.ps1 up)"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--hub", default=DEFAULT_HUB)
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--key", default=DEFAULT_KEY)
    ap.add_argument("--agents", default="deepseek,opencode,codex")
    ap.add_argument("--home", default=None, help="override home dir (testing)")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--skip-probe", action="store_true")
    a = ap.parse_args()

    home = pathlib.Path(a.home or os.path.expanduser("~"))
    env_dir = home / ".openagents" / "env"
    if not a.dry_run:
        env_dir.mkdir(parents=True, exist_ok=True)

    print(f"[info] env dir = {env_dir}")
    print(f"[info] hub     = {a.hub}")
    print(f"[info] model   = {a.model}")
    if not a.skip_probe:
        print(probe(a.hub))

    written = []
    for agent in [x.strip() for x in a.agents.split(",") if x.strip()]:
        p = env_dir / f"{agent}.env"
        v = agent_vars(agent, a.hub, a.model, a.key)
        kept, text = merge_env(p, v, a.dry_run)
        written.append((p, text))
        print(f"[ok]   {p}  (vars={len(v)} kept={kept})")

    for p, text in written:
        print(f"--- {p.name} ---")
        for line in text.splitlines():
            print("    " + line)
    print("[done] open the launcher, add the agent, keep the model id as-is.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
