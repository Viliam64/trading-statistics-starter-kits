import importlib.util
import json
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import patch
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'shared'))
import session

def load(name, relative):
    spec = importlib.util.spec_from_file_location(name, ROOT / relative)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module

risk = load('risk_guard', '01-langchain-risk-guard/risk_guard.py')
coach = load('weekly_coach', '02-crewai-weekly-coach/weekly_coach.py')

class FakeSession:
    def __init__(self):
        self.calls = []
    def call(self, name, args):
        self.calls.append((name, args))
        if name == 'calculate_risk_of_ruin':
            return {'ruin_probability': 5, 'risk_curve': [{'risk_pct': 1, 'ruin_probability': 5}]}
        if name == 'run_monte_carlo':
            return {'probability_of_ruin_pct': 6, 'money_currency': 'EUR'}
        return {'review': {'strategy': 'PRIVATE NAME', 'net_pnl': 789123, 'target': 800000,
            'year': 2026, 'week': 48, 'trades': 20, 'win_rate_pct': 60, 'loss_streak_weeks': 2,
            'drawdown_from_peak': 1500, 'target_hit': False,
            'flags': ['PRIVATE TEXT'], 'notes': 'SECRET NOTE',
            'adherence': {'total': 20, 'according_to_plan': 18, 'according_to_strategy': 19}}}

class StarterTests(unittest.TestCase):
    def test_threshold_below_one(self):
        self.assertEqual(session.risk_flag(.99), 'below_1_percent_not_a_guarantee')
    def test_threshold_one(self):
        self.assertEqual(session.risk_flag(1), 'elevated_1_to_5_percent')
    def test_threshold_five(self):
        self.assertEqual(session.risk_flag(5), 'elevated_1_to_5_percent')
    def test_threshold_above_five(self):
        self.assertEqual(session.risk_flag(5.01), 'above_5_percent')
    def test_missing_probability_never_passes(self):
        for value in (None, '1', True, float('nan'), float('inf'), -1, 101):
            with self.subTest(value=value), self.assertRaises(ValueError):
                session.risk_flag(value)
    def test_all_writes_refused_before_transport(self):
        s = session.Session('https://example.com/mcp-readonly', 'fake-test-token')
        with patch.object(s, 'rpc') as rpc:
            for name in ('log_trade', 'log_note', 'create_weekly_report', 'unknown'):
                with self.assertRaises(ValueError):
                    s.call(name, {})
            rpc.assert_not_called()
    def test_oauth_and_first_strategy_read(self):
        s = session.Session('https://example.com/mcp-readonly', 'fake-test-token')
        def request(url, payload, headers):
            self.assertEqual(headers['Authorization'], 'Bearer fake-test-token')
            if payload['method'] == 'initialize':
                return {'result': {'protocolVersion': '2025-03-26'}}, {'Mcp-Session-Id': 'test-session'}
            if payload['method'] == 'notifications/initialized':
                self.assertNotIn('id', payload)
                return None, {}
            if payload['method'] == 'tools/list':
                return {'result': {'tools': [{'name': 'list_strategies'}]}}, {}
            self.assertEqual(payload['params']['name'], 'list_strategies')
            self.assertEqual(headers['Mcp-Session-Id'], 'test-session')
            return {'result': {'structuredContent': {'strategies': [{'id': 'chosen'}]}}}, {}
        with patch.object(session.client, 'request_json', side_effect=request) as transport:
            self.assertEqual(s.start(), {'strategies': [{'id': 'chosen'}]})
            self.assertEqual(transport.call_count, 4)
    def test_discovery_and_full_endpoint_rejected(self):
        with patch.object(session.client, 'authorize') as authorize:
            for endpoint in ('mcp', 'mcp-discovery'):
                with self.assertRaises(ValueError):
                    session.connect('https://example.com/' + endpoint, 'chosen')
            authorize.assert_not_called()
    def test_selection_must_exist(self):
        with patch.object(session.client, 'authorize', return_value='fake-test-token'), patch.object(session.Session, 'start', return_value={'strategies': [{'id': 'other'}]}):
            with self.assertRaises(ValueError):
                session.connect('https://example.com/mcp-readonly', 'chosen')
    def test_tool_errors_stop(self):
        s = session.Session('https://example.com/mcp-readonly', 'fake-test-token')
        s.names = {'get_weekly_review'}
        for result in ({'isError': True}, {'content': [{'type': 'text', 'text': 'not JSON'}]}, {'structuredContent': {'error': 'denied'}}):
            with patch.object(s, 'rpc', return_value={'result': result}), self.assertRaises(RuntimeError):
                s.call('get_weekly_review', {})
    def test_simulation_inputs_and_no_money_conversion(self):
        s = FakeSession()
        output = session.risk_report(s, 'chosen', 2026, 25000, 1)
        self.assertEqual(s.calls[0], ('calculate_risk_of_ruin', {'strategy_id': 'chosen', 'year': 2026, 'risk_pct': 1,
            'ruin_pct': 50, 'trades': 100, 'seed': 42, 'include_risk_curve': True}))
        self.assertEqual(s.calls[1], ('run_monte_carlo', {'strategy_id': 'chosen', 'history_year': 2026,
            'starting_equity': 25000, 'weeks': 52, 'simulations': 1000, 'seed': 42, 'ruin_drawdown_pct': 50}))
        self.assertEqual(output['weekly_bootstrap']['money_currency'], 'EUR')
        self.assertEqual(output['flags']['weekly_peak_drawdown'], 'above_5_percent')
    def test_provider_allowlist_excludes_private_money_and_text(self):
        s = FakeSession()
        facts = session.review_facts(s, 'chosen', 2026, 48)
        self.assertEqual(set(facts), {'year', 'week', 'trades', 'win_rate_pct', 'loss_streak_weeks', 'adherence', 'target_hit', 'below_yearly_profit_peak'})
        self.assertEqual(facts['adherence']['according_to_plan'], 18)
        self.assertTrue(facts['below_yearly_profit_peak'])
        self.assertNotIn('PRIVATE', json.dumps(facts))
        self.assertNotIn('789123', json.dumps(facts))
        self.assertEqual(s.calls, [('get_weekly_review', {'strategy_id': 'chosen', 'year': 2026, 'week_number': 48})])
    def test_unknown_peak_is_not_reported_as_clear(self):
        for value in (None, True, float('nan'), float('inf'), 'unknown'):
            s = FakeSession()
            with patch.object(s, 'call', return_value={'review': {'drawdown_from_peak': value}}):
                self.assertIsNone(session.review_facts(s, 'chosen', 2026, 48)['below_yearly_profit_peak'])
    def test_real_langchain_runnable(self):
        try:
            import langchain_core
        except ImportError:
            self.skipTest('Install LangChain requirements for Runnable integration.')
        s = FakeSession()
        result = risk.pipeline(s).invoke({'strategy_id': 'chosen', 'year': 2026, 'equity': 25000, 'risk_pct': 1})
        self.assertEqual(result['trade_ruin']['ruin_probability'], 5)
        self.assertEqual(len(s.calls), 2)
    def test_crewai_no_tools_and_no_memory(self):
        objects = []
        class Object:
            def __init__(self, **kwargs):
                self.kwargs = kwargs
                objects.append(self)
            def kickoff(self):
                return 'mock commentary'
        fake = types.ModuleType('crewai')
        fake.Agent = fake.Task = fake.Crew = fake.LLM = Object
        fake.Process = types.SimpleNamespace(sequential='sequential')
        with patch.dict(sys.modules, {'crewai': fake}):
            self.assertEqual(coach.crew_comment({'trades': 20}, 'openai/gpt-4o-mini'), 'mock commentary')
        agents = [o for o in objects if 'role' in o.kwargs]
        self.assertEqual(len(agents), 2)
        for agent in agents:
            self.assertEqual(agent.kwargs['tools'], [])
            self.assertFalse(agent.kwargs['allow_delegation'])
        self.assertFalse(objects[-1].kwargs['memory'])
    def test_default_coach_never_calls_provider(self):
        argv = ['weekly_coach.py', '--server-url', 'https://example.com/mcp-readonly', '--strategy-id', 'chosen', '--year', '2026', '--week', '48']
        with patch.object(sys, 'argv', argv), patch.object(coach, 'connect_from_args', return_value=FakeSession()), patch.object(coach, 'crew_comment') as model, patch('builtins.print'):
            self.assertEqual(coach.main(), 0)
            model.assert_not_called()

    def test_real_crewai_workflow_with_local_fake_model(self):
        import os
        os.environ['OTEL_SDK_DISABLED'] = 'true'
        os.environ['CREWAI_TELEMETRY_DISABLED'] = 'true'
        try:
            from crewai import BaseLLM
        except ImportError:
            self.skipTest('Install CrewAI requirements for local orchestration integration.')
        calls = []
        class LocalModel(BaseLLM):
            def call(self, messages, **kwargs):
                calls.append(messages)
                return 'Final Answer: Review adherence counts and loss streak; exposure size is unknown.'
        with patch('crewai.LLM', return_value=LocalModel(model='local-test')):
            result = coach.crew_comment({'trades': 20, 'loss_streak_weeks': 2}, 'local-test')
        self.assertIn('exposure size is unknown', result)
        self.assertEqual(len(calls), 2)

    def test_canonical_oauth_helper_is_unchanged(self):
        canonical = ROOT.parent / 'public/downloads/trading_statistics_client.py'
        if not canonical.exists():
            self.skipTest('Canonical helper is only available inside the application checkout.')
        self.assertEqual((ROOT / 'shared/trading_statistics_client.py').read_bytes(), canonical.read_bytes())

if __name__ == '__main__':
    unittest.main()
