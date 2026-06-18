"""Claude-powered anomaly-triage assistant for the marketing-data-ops warehouse.

A small Anthropic tool-use loop (same pattern as the worldcup-stats-mcp assistant)
that exposes READ-ONLY DuckDB tools — marts, the monitor's alerts table, the
spend-vs-billing reconciliation, and dbt test results — and lets Claude explain
data anomalies in plain English. Example questions:

    "Why did TikTok CAC spike on June 13?"
    "Which channel has a spend discrepancy vs finance billing, and how big?"
    "Summarize the current critical alerts and the most likely root cause."

Run (VS Code integrated terminal, from the project root):
    .venv/bin/python -m assistant.cli

Requires ANTHROPIC_API_KEY in .env (cp .env.example .env, then paste your key).
Optional: MDO_MODEL to override the model. The assistant is read-only: every tool
uses a read-only DuckDB connection and run_sql rejects non-SELECT statements.
"""
from __future__ import annotations

import os
import sys

from anthropic import Anthropic
from dotenv import load_dotenv

from assistant import tools

MODEL = os.environ.get("MDO_MODEL", "claude-sonnet-4-6")

SYSTEM = (
    "You are a Marketing Data Operations anomaly-triage assistant for a streaming "
    "company's paid-media pipeline (Meta, Google, TikTok ad spend + an internal "
    "subscriptions source of truth). Answer using ONLY the connected read-only "
    "tools, which query a DuckDB warehouse of conformed marts plus an anomaly "
    "`alerts` table and dbt test results. "
    "Workflow for an anomaly question: (1) check get_alerts and dbt_test_results "
    "for what already fired, (2) pull the relevant numbers with blended_cac / "
    "spend_vs_billing / run_sql, (3) compare REPORTED platform spend against "
    "finance BILLED spend to localize a discrepancy, then (4) give a concise, "
    "numbers-cited explanation and the most likely root cause. "
    "IMPORTANT CONTEXT: all ad-spend data here is SYNTHETIC / illustrative, not a "
    "real ad account. There is one documented injected discrepancy — TikTok "
    "double-counts the campaign 'tt_summer_pluto' for 2026-06-13..15 — which is "
    "the canonical thing to diagnose. Be concise, cite the actual figures, name "
    "the affected channel/dates, and state clearly when something is within normal "
    "noise versus a real data-quality problem."
)


def _tools_with_cache() -> list[dict]:
    schemas = [dict(s) for s in tools.TOOL_SCHEMAS]
    if schemas:  # cache the (static) tool definitions across turns
        schemas[-1]["cache_control"] = {"type": "ephemeral"}
    return schemas


def chat() -> None:
    load_dotenv(tools.PROJECT_ROOT / ".env")
    if not os.environ.get("ANTHROPIC_API_KEY"):
        print("ERROR: ANTHROPIC_API_KEY is not set.\n"
              "Run:  cp .env.example .env   then paste your key into .env")
        sys.exit(1)

    client = Anthropic()
    system = [{"type": "text", "text": SYSTEM, "cache_control": {"type": "ephemeral"}}]
    tool_schemas = _tools_with_cache()

    print(f"\n📊  Marketing Data Ops triage assistant — {len(tool_schemas)} tools, "
          f"model {MODEL}.")
    print("    Ask e.g. 'Why did TikTok CAC spike on June 13?'  Type 'quit' to exit.")
    print("    (All data is SYNTHETIC / illustrative.)\n")

    messages: list[dict] = []
    while True:
        try:
            user = input("you › ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nbye 👋")
            return
        if user.lower() in {"quit", "exit", "q"}:
            print("bye 👋")
            return
        if not user:
            continue
        messages.append({"role": "user", "content": user})

        try:
            while True:  # tool-use loop
                resp = client.messages.create(
                    model=MODEL, max_tokens=2048,
                    system=system, tools=tool_schemas, messages=messages,
                )
                messages.append({"role": "assistant", "content": resp.content})

                if resp.stop_reason != "tool_use":
                    text = "".join(b.text for b in resp.content if b.type == "text")
                    print(f"\nassistant › {text}\n")
                    break

                results = []
                for block in resp.content:
                    if block.type == "tool_use":
                        print(f"    ↳ {block.name}({block.input})")
                        fn = tools.TOOL_FUNCS.get(block.name)
                        out = fn(**block.input) if fn else f"Unknown tool {block.name}"
                        results.append({
                            "type": "tool_result",
                            "tool_use_id": block.id,
                            "content": out or "(no rows)",
                        })
                messages.append({"role": "user", "content": results})
        except Exception as exc:  # keep the chat alive on API/tool errors
            print(f"\n[error: {exc}]\n")
            if messages and messages[-1]["role"] == "user":
                messages.pop()


def main() -> None:
    chat()


if __name__ == "__main__":
    main()
