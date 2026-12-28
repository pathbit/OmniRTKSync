#!/usr/bin/env python3
"""Measures an agent's real consumption profile from the Claude Code history.

Reads ONLY the numeric `usage` fields, `message.id` and `timestamp`. No
conversation content is read, aggregated or printed.

A caveat that changes the result: a single API response is usually written as
SEVERAL `type: "assistant"` lines (text + each tool block), all with the same
`message.id` and the same `usage` object. Counting lines inflates requests and
tokens by ~2x. Here each `message.id` counts once, and the inflation factor is
printed at the end, measured -- not estimated.

REPRODUCIBILITY. The history is a LIVING corpus: it grows with every session, so
running without a cutoff today and tomorrow gives different numbers, and neither
is wrong. To publish a number someone else can check, use `--until`: session
files are append-only, so the cut up to a past instant no longer changes (unless
someone deletes old sessions from disk).

    ./.venv/bin/python tools/measure_agent_usage.py --until 2026-09-13T00:00:00Z

Without `--until` the script reads the whole history, which is what you want when
you are measuring YOUR machine to size YOUR team.
"""

import argparse
import glob
import json
import os
import statistics
from datetime import datetime, timedelta, timezone

HISTORY_ROOT = os.path.expanduser("~/.claude/projects")
IDLE_GAP = timedelta(minutes=20)   # gap that ends an "active hour"
MIN_TURNS_PER_SESSION = 10         # a session that is too short says nothing about pace
MIN_ACTIVE_SECONDS = 300


def parse_instant(text):
    """Reads an ISO-8601 instant and returns it zone-aware, so it can be compared."""
    moment = datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment


def read_session(path, until=None, tally=None):
    """Returns the unique turns of a session file, ordered in time.

    `tally` accumulates, over ALL files and before any session filter, the number of
    response lines and the number of distinct `message.id` values: the ratio between
    the two measures the inflation from counting line by line.
    """
    turns = {}
    try:
        with open(path, "r", encoding="utf-8", errors="ignore") as handle:
            for line in handle:
                if '"usage"' not in line:
                    continue
                try:
                    record = json.loads(line)
                except Exception:
                    continue
                if record.get("type") != "assistant":
                    continue
                message = record.get("message") or {}
                usage = message.get("usage") or {}
                if not isinstance(usage, dict):
                    continue
                fresh_input = usage.get("input_tokens") or 0
                cache_write = usage.get("cache_creation_input_tokens") or 0
                cache_read = usage.get("cache_read_input_tokens") or 0
                output = usage.get("output_tokens") or 0
                if fresh_input + cache_write + cache_read + output <= 0:
                    continue
                try:
                    when = parse_instant(record.get("timestamp"))
                except Exception:
                    continue
                # The cutoff applies per TURN, not per file: a session that started
                # before it and went on after counts only with the part before the cutoff.
                if until is not None and when >= until:
                    continue
                # Deduplication: one API response = one message.id, not one line.
                # Among the lines that repeat the id, the one with the largest count stays: the
                # first ones may carry a still partial `output_tokens`.
                message_id = message.get("id") or f"{path}:{when.isoformat()}"
                if tally is not None:
                    tally["lines"] += 1
                    tally["ids"].add(message_id)
                candidate = (when, fresh_input + cache_write, output, cache_read)
                previous = turns.get(message_id)
                if previous is None or sum(candidate[1:]) > sum(previous[1:]):
                    turns[message_id] = candidate
    except Exception:
        return []
    return sorted(turns.values(), key=lambda t: t[0])


def active_seconds(turns):
    """Time the agent was actually sending requests, ignoring long pauses."""
    total = 0.0
    for previous, current in zip(turns, turns[1:]):
        delta = current[0] - previous[0]
        if timedelta(0) <= delta <= IDLE_GAP:
            total += delta.total_seconds()
    return total


def percentile(values, fraction):
    ordered = sorted(values)
    if not ordered:
        return float("nan")
    index = int(round(fraction * (len(ordered) - 1)))
    return ordered[max(0, min(len(ordered) - 1, index))]


parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
parser.add_argument(
    "--until",
    metavar="ISO",
    help="Ignores turns from this ISO-8601 instant on (e.g. 2026-09-13T00:00:00Z). "
         "It is what makes the measurement reproducible: history only grows forward.",
)
args = parser.parse_args()
cutoff = parse_instant(args.until) if args.until else None

billable_input, output_tokens, cached_input, total_input = [], [], [], []
request_rates, session_spans = [], []
grand_billable = grand_output = grand_cached = grand_turns = 0
tally = {"lines": 0, "ids": set()}

for session_path in glob.glob(os.path.join(HISTORY_ROOT, "**", "*.jsonl"), recursive=True):
    turns = read_session(session_path, until=cutoff, tally=tally)
    if len(turns) < MIN_TURNS_PER_SESSION:
        continue
    elapsed = active_seconds(turns)
    if elapsed < MIN_ACTIVE_SECONDS:
        continue
    count = len(turns)
    billable_input.append(sum(t[1] for t in turns) / count)
    output_tokens.append(sum(t[2] for t in turns) / count)
    cached_input.append(sum(t[3] for t in turns) / count)
    total_input.append(sum(t[1] + t[3] for t in turns) / count)
    request_rates.append(count / (elapsed / 3600.0))
    session_spans.append((turns[0][0], turns[-1][0]))
    grand_billable += sum(t[1] for t in turns)
    grand_output += sum(t[2] for t in turns)
    grand_cached += sum(t[3] for t in turns)
    grand_turns += count

# Prints the path WITHOUT expanding `~`: this script's output is pasted into
# the wiki, and a home path carries the machine's username.
print("history read                                : ~/.claude/projects/**/*.jsonl")
print(f"cutoff (--until)                            : {args.until or 'none -- living corpus, not reproducible'}")
print(f"sessions analyzed                           : {len(request_rates)}")
print(f"unique turns (dedup by message.id)          : {grand_turns}")
print(f"T_in  input counted for ITPM     median     : {statistics.median(billable_input):.0f}")
print(f"T_in  input counted for ITPM     p90        : {percentile(billable_input, 0.90):.0f}")
print(f"T_out output                     median     : {statistics.median(output_tokens):.0f}")
print(f"T_out output                     p90        : {percentile(output_tokens, 0.90):.0f}")
print(f"T_cache cache read               median     : {statistics.median(cached_input):.0f}")
print(f"T_tot total input (counted+cache) median    : {statistics.median(total_input):.0f}")
print(f"T_tot total input (counted+cache) p90       : {percentile(total_input, 0.90):.0f}")
print(f"R_h   requests per active hour   median     : {statistics.median(request_rates):.0f}")
print(f"R_h   requests per active hour   p90        : {percentile(request_rates, 0.90):.0f}")
total_all = grand_billable + grand_output + grand_cached
print(f"cache read share of total                   : {grand_cached / total_all * 100:.1f}%")
print(f"total input / counted input ratio           : "
      f"{statistics.median(total_input) / statistics.median(billable_input):.1f}x")

# Concurrency: how many sessions overlap in time. On a single-operator machine
# this measures subagent parallelism, not team concurrency.
events = []
for start, end in session_spans:
    events.append((start, 1))
    events.append((end, -1))
events.sort()
open_sessions = peak = 0
for _, delta in events:
    open_sessions += delta
    peak = max(peak, open_sessions)
print(f"peak concurrent sessions                    : {peak}")

# Inflation from counting lines instead of responses. Counted over ALL files,
# before the session filters: it is the factor that puts whoever reads the
# history without deduplicating off by two. Here it stops being a claim and
# becomes script output.
distinct_ids = len(tally["ids"])
inflation = tally["lines"] / distinct_ids if distinct_ids else float("nan")
print(f"response lines (with usage)                 : {tally['lines']}")
print(f"distinct message.id                         : {distinct_ids}")
print(f"inflation from counting lines, not responses: {inflation:.2f}x")
