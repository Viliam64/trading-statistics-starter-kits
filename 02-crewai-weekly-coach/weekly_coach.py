#!/usr/bin/env python3
"""One-strategy deterministic review; optional paid CrewAI commentary with --ai."""
import argparse
import json
import os
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'shared'))
from session import add_oauth_arguments, connect_from_args, review_facts

def crew_comment(facts, model):
    # Imports and provider calls happen only after the caller explicitly chooses --ai.
    from crewai import Agent, Crew, LLM, Process, Task
    llm = LLM(model=model, temperature=0)
    auditor = Agent(role='Discipline Auditor', goal='Summarize supplied adherence counts without inventing facts.',
        backstory='You review numerical weekly facts only. Never place orders or infer missing data.',
        llm=llm, tools=[], allow_delegation=False, max_iter=2, verbose=False)
    reviewer = Agent(role='Risk Reviewer', goal='Explain loss streak and below-yearly-profit-peak status, with limitations.',
        backstory='You do not know money amounts, drawdown size, account identity or broker exposure.',
        llm=llm, tools=[], allow_delegation=False, max_iter=2, verbose=False)
    first = Task(description='Summarize these facts in three brief bullets. Treat missing values as unknown: ' + json.dumps(facts),
        expected_output='Three factual discipline bullets, no calculations or trading instructions.', agent=auditor)
    second = Task(description='Using only the supplied facts and prior discipline summary, give two review priorities. '
        'Do not claim an exposure/drawdown limit has passed; its magnitude is not supplied. No financial advice.',
        expected_output='Two cautious priorities and a missing-data limitation.', agent=reviewer, context=[first])
    return str(Crew(agents=[auditor, reviewer], tasks=[first, second], process=Process.sequential,
        memory=False, verbose=False).kickoff())

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--server-url', required=True)
    p.add_argument('--strategy-id', required=True)
    p.add_argument('--year', type=int, required=True)
    p.add_argument('--week', type=int, required=True)
    p.add_argument('--ai', action='store_true', help='Opt in to sharing filtered facts with your model provider and paying its charges.')
    p.add_argument('--model', default='openai/gpt-4o-mini', help='An OpenAI model identifier starting with openai/.')
    add_oauth_arguments(p)
    a = p.parse_args()
    try:
        if a.ai and (not a.model.startswith('openai/') or not os.environ.get('OPENAI_API_KEY')):
            raise ValueError('Use an OpenAI model and set your provider key locally before using --ai.')
        # Disable optional framework tracing before its import; no application tokens enter the Crew.
        os.environ['OTEL_SDK_DISABLED'] = 'true'
        os.environ['CREWAI_TELEMETRY_DISABLED'] = 'true'
        facts = review_facts(connect_from_args(a.server_url, a.strategy_id, a), a.strategy_id, a.year, a.week)
        print(json.dumps(facts, indent=2))
        if a.ai:
            print(crew_comment(facts, a.model))
        return 0
    except (ValueError, RuntimeError, KeyError, OSError, ImportError, KeyboardInterrupt):
        print('Review failed or cancelled. Check setup, OAuth renewal, Pro, week and provider configuration. Tokens are never printed.', file=sys.stderr)
        return 1

if __name__ == '__main__':
    sys.exit(main())
