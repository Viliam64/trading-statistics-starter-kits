#!/usr/bin/env python3
"""A real LangChain Runnable pipeline, without a language model or provider cost."""
import argparse
import json
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'shared'))
from session import add_oauth_arguments, connect_from_args, risk_report

def pipeline(session):
    from langchain_core.runnables import RunnableLambda
    return RunnableLambda(lambda inputs: risk_report(session, **inputs))

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--server-url', required=True)
    p.add_argument('--strategy-id', required=True)
    p.add_argument('--year', type=int, required=True)
    p.add_argument('--starting-equity', type=float, required=True, help='Explicit starting equity in account base currency.')
    p.add_argument('--risk-pct', type=float, default=1)
    add_oauth_arguments(p)
    a = p.parse_args()
    try:
        session = connect_from_args(a.server_url, a.strategy_id, a)
        result = pipeline(session).invoke({'strategy_id': a.strategy_id, 'year': a.year,
            'equity': a.starting_equity, 'risk_pct': a.risk_pct})
        print(json.dumps(result, indent=2))
        return 0
    except (ValueError, RuntimeError, KeyError, OSError, ImportError, KeyboardInterrupt):
        print('Risk check failed or cancelled. Check setup, OAuth renewal, Pro and historical data. Tokens are never printed.', file=sys.stderr)
        return 1

if __name__ == '__main__':
    sys.exit(main())
