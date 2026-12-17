#!/usr/bin/env python3
"""Contract test for the shipped consolidate-memory dispatcher job.

Checks jobs/consolidate-memory.json against what the README "Deploy" section and
SKILL.md "Scheduled runs" promise: the five tenant values, a direct job that
posts only through the tenant notify command, a pass report on NEEDS_RUN, the
scanner warning on ERROR, silence on SKIP, and done and FAILED lines that the
dispatcher can tell apart. It also runs notify.py against stand-in notify
commands.

The full `scheduled-job-definition.v1` validation needs the dispatcher's
contract module, which ships with the dispatcher, not with this plugin. Point
SCHEDULED_JOB_CONTRACTS at its `scheduled_job_contracts.py` to run that half;
without it the half is reported as skipped, and the local checks still run.

Usage: python3 tests/smoke-consolidate-memory-job.py   (exit 0 = all pass)
"""

import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

PLUGIN = Path(__file__).resolve().parent.parent
JOB_FILE = PLUGIN / "jobs" / "consolidate-memory.json"
README = PLUGIN / "README.md"
SKILL = PLUGIN / "skills" / "consolidate-memory" / "SKILL.md"
NOTIFY = PLUGIN / "skills" / "consolidate-memory" / "notify.py"
PLACEHOLDER = re.compile(r"\{\{([^{}]*)\}\}")
SAMPLE_VALUES = {
    "memory_dir": "/home/example-agent/.claude/projects/-home-example-agent/memory",
    "agent_vault": "/home/example-agent/example-vault",
    "notify_command": "/home/example-agent/.local/bin/post-to-operator example-agent",
    "operator_dm": "100000000000000000",
    "working_dir": "/home/example-agent",
}

PASSED = 0


def check(cond, label):
    global PASSED
    if not cond:
        print(f"FAIL: {label}")
        raise AssertionError(label)
    PASSED += 1
    print(f"ok: {label}")


def placeholders(job):
    texts = [v for v in job.values() if isinstance(v, str)]
    texts += list((job.get("env") or {}).values())
    return {name for text in texts for name in PLACEHOLDER.findall(text)}


def check_local(job):
    check(job.get("id") == JOB_FILE.stem, "job id matches its file name (the dispatcher refuses a mismatch)")
    check(job.get("post_mode") == "direct",
          "post_mode is direct: a webhook job fails on a silent run and cannot reach a DM")
    check("post_to" in job, "post_to is set: the dispatcher reads it in direct mode too")
    check(job.get("mcp_config") == "none", "the job loads no MCP servers")
    check(set(job.get("requires", {})) == set(SAMPLE_VALUES),
          "requires names exactly memory_dir, agent_vault, notify_command, operator_dm, working_dir")
    check(placeholders(job) == set(job.get("requires", {})),
          "every placeholder is declared in requires, and every requires entry is used")
    env = job.get("env", {})
    check(env.get("CONSOLIDATE_MEMORY_NOTIFY") == "{{notify_command}}",
          "the notify command reaches the job as CONSOLIDATE_MEMORY_NOTIFY")
    check(env.get("CONSOLIDATE_MEMORY_DIR") == "{{memory_dir}}" and env.get("AGENT_VAULT") == "{{agent_vault}}",
          "the memory dir and the vault reach the job as CONSOLIDATE_MEMORY_DIR and AGENT_VAULT")
    check(job.get("vault_sync") == "{{agent_vault}}" and job.get("vault_paths") == [],
          "the dispatcher pulls the vault and commits nothing; the pass commits its own promotions")

    prompt = job["prompt"]
    done = job["expected_stdout_start"]
    check(f"`{done} (" in prompt, "the prompt's success line starts with expected_stdout_start")
    failed_line = re.search(r"`(consolidate-memory: FAILED[^`]*)`", prompt)
    check(failed_line is not None and done not in failed_line.group(1),
          "the FAILED line lacks expected_stdout_start, so a failed notify fails the run")
    check("whole final response is exactly one summary line" in prompt and "no text before it" in prompt,
          "the prompt makes the summary the whole final response, so stdout starts with expected_stdout_start")
    check("Do not print the skill's scheduled-SKIP `PASS: auto-memory healthy` line" in prompt
          and "the step 7 report" in prompt.split("FINAL RESPONSE.", 1)[-1],
          "the prompt keeps the skill's PASS line and the report out of stdout")
    check("VERDICT: NEEDS_RUN, once the pass has finished" in prompt and "VERDICT: ERROR: send" in prompt,
          "the prompt notifies on NEEDS_RUN (after the pass) and on ERROR")
    check("On VERDICT: SKIP, call nothing" in prompt, "the prompt calls nothing on SKIP")
    check("at most once per run" in prompt, "the notify command runs at most once per run")
    check("skills/consolidate-memory/notify.py" in prompt and '"$CONSOLIDATE_MEMORY_NOTIFY" <' not in prompt,
          "the prompt sends through notify.py, which runs the notify command line without a shell")
    check("--dir" in prompt and "$CONSOLIDATE_MEMORY_DIR" in prompt and "never a dir derived from the cwd" in prompt,
          "the prompt passes the configured memory dir to scan.py, never one derived from the cwd")
    check("never the operator-requested override" in prompt,
          "a scheduled run never takes the skill's operator-requested override")
    check("\u2014" not in json.dumps(job, ensure_ascii=False) and "\u2013" not in json.dumps(job, ensure_ascii=False),
          "the job holds no em or en dash")


def check_docs(job):
    readme = README.read_text(encoding="utf-8")
    for name in SAMPLE_VALUES:
        check(f"`{name}`" in readme, f"README deploy section names the {name} value")
    check('"use": "memory-hygiene/consolidate-memory"' in readme, "README shows the `use` entry")
    check("04:30 America/Los_Angeles" in readme and job["cron"] == "30 4 * * 0"
          and job["timezone"] == "America/Los_Angeles", "README and the job agree on the schedule")
    check("45-minute" in readme and job["timeout_seconds"] == 45 * 60,
          "README and the job agree on the timeout")
    check(f"`{job['model']}` model" in readme, "README and the job agree on the model")
    check("`consolidate-memory: done`" in readme and "consolidate-memory: FAILED" in readme,
          "README names the done and FAILED lines")
    skill = SKILL.read_text(encoding="utf-8")
    check("jobs/consolidate-memory.json" in skill and "notify.py" in skill,
          "SKILL.md points scheduled runs at the shipped job and notify.py")
    check("`consolidate-memory: done (SKIP, silent)` line takes the place of this PASS" in skill,
          "SKILL.md's scheduled SKIP step defers to the job's done line")
    check("whole final response is one line" in skill and "whole final response is one line" in readme,
          "SKILL.md and README say the done line is the job's whole final response")
    check("If the operator's job posts a digest" not in skill,
          "SKILL.md no longer leaves the report to a tenant's own job")
    for text, name in ((readme, "README"), (skill, "SKILL.md")):
        check("~/.config/memory-hygiene/memory-routing.json" in text, f"{name} names the routing config path")


def check_notify():
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        sink = tmp / "posted.txt"
        poster = tmp / "post-to-operator"
        poster.write_text(f"#!/bin/sh\ncat > '{sink}'\nexit \"${{1:-0}}\"\n", encoding="utf-8")
        poster.chmod(0o755)

        def run(value):
            env = dict(os.environ)
            if value is None:
                env.pop("CONSOLIDATE_MEMORY_NOTIFY", None)
            else:
                env["CONSOLIDATE_MEMORY_NOTIFY"] = value
            return subprocess.run([sys.executable, "-I", str(NOTIFY)], input="report body\n",
                                  capture_output=True, text=True, env=env)

        done = run(f"{poster} 0")
        check(done.returncode == 0 and sink.read_text(encoding="utf-8") == "report body\n",
              "notify.py hands stdin to the notify command and exits 0 when it posts")
        done = run(f"{poster} 3")
        check(done.returncode == 1 and "exited 3" in done.stderr,
              "notify.py exits non-zero, naming the exit code, when the notify command fails")
        done = run(None)
        check(done.returncode == 1 and "unset or empty" in done.stderr, "notify.py refuses an unset command")
        done = run(str(tmp / "missing-poster"))
        check(done.returncode == 1 and "could not run" in done.stderr, "notify.py refuses a missing program")
        done = run("'unterminated")
        check(done.returncode == 1 and "does not parse" in done.stderr, "notify.py refuses an unparseable value")
        sink.unlink()
        done = run(f"{poster} 0; touch {tmp / 'shell-ran'}")
        check(not (tmp / "shell-ran").exists(), "notify.py runs the command without a shell")


def load_contracts():
    path = os.environ.get("SCHEDULED_JOB_CONTRACTS")
    if not path or not Path(path).is_file():
        return None
    spec = importlib.util.spec_from_file_location("scheduled_job_contracts", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def check_contract(raw):
    contracts = load_contracts()
    if contracts is None:
        print("SKIP: scheduled-job-definition.v1 validation "
              "(set SCHEDULED_JOB_CONTRACTS to the dispatcher's scheduled_job_contracts.py)")
        return
    definition = contracts.JobDefinition.from_dict(raw)
    check(definition.job_id == "consolidate-memory", "the contract accepts the definition")
    entry = contracts.JobEnablement.from_dict({
        "schema": contracts.ENABLEMENT_SCHEMA,
        "jobs": {"consolidate-memory": {"use": "memory-hygiene/consolidate-memory",
                                        "values": SAMPLE_VALUES}},
    }).jobs["consolidate-memory"]
    job = contracts.resolve_job("memory-hygiene", definition, entry)
    check(job["post_to"] == SAMPLE_VALUES["operator_dm"] and job["post_mode"] == "direct",
          "a tenant entry with only the five values resolves to a direct job on the DM")
    check(job["vault_sync"] == SAMPLE_VALUES["agent_vault"] and job["env"]["AGENT_VAULT"] == SAMPLE_VALUES["agent_vault"],
          "the resolved job syncs and names the tenant's vault")
    check(job["env"]["CONSOLIDATE_MEMORY_NOTIFY"] == SAMPLE_VALUES["notify_command"]
          and job["env"]["CONSOLIDATE_MEMORY_DIR"] == SAMPLE_VALUES["memory_dir"],
          "the resolved job carries the tenant notify command and memory dir")


def main():
    raw = json.loads(JOB_FILE.read_text(encoding="utf-8"))
    check_local(raw)
    check_docs(raw)
    check_notify()
    check_contract(raw)
    print(f"\nALL {PASSED} CHECKS PASSED")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except AssertionError:
        print("\nSMOKE TEST FAILED")
        sys.exit(1)
