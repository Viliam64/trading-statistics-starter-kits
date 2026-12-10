"""Read/compute-only transport. Uses the existing browser OAuth/PKCE helper."""
import json
import math
import trading_statistics_client as client

ALLOWED_TOOLS = frozenset({'list_strategies', 'calculate_risk_of_ruin', 'run_monte_carlo', 'get_weekly_review'})

class Session:
    def __init__(self, server_url, token):
        self.server_url = client.https_url(server_url)
        self.headers = {'Authorization': 'Bearer ' + token, 'Accept': 'application/json, text/event-stream'}
        self.next_id = 1
        self.names = set()

    def rpc(self, method, params=None, notify=False):
        payload = {'jsonrpc': '2.0', 'method': method}
        if params is not None:
            payload['params'] = params
        if not notify:
            payload['id'] = self.next_id
            self.next_id += 1
        message, headers = client.request_json(self.server_url, payload, self.headers)
        sid = next((v for k, v in headers.items() if k.lower() == 'mcp-session-id'), None)
        if sid:
            self.headers['Mcp-Session-Id'] = sid
        if message and 'error' in message:
            raise RuntimeError('MCP rejected the request.')
        return message

    def start(self):
        init = self.rpc('initialize', {'protocolVersion': '2025-03-26', 'capabilities': {},
                                       'clientInfo': {'name': 'ocarrat-starter-kit', 'version': '1.0'}})
        self.headers['MCP-Protocol-Version'] = init['result']['protocolVersion']
        self.rpc('notifications/initialized', notify=True)
        self.names = {t['name'] for t in self.rpc('tools/list', {})['result']['tools']}
        return self.call('list_strategies', {})  # First account action is always a strategy read.

    def call(self, name, arguments):
        if name not in ALLOWED_TOOLS:
            raise ValueError('Only the four explicitly allowed read/compute tools are available.')
        if name not in self.names:
            raise RuntimeError('Required tool is unavailable at this endpoint.')
        result = self.rpc('tools/call', {'name': name, 'arguments': arguments})['result']
        if result.get('isError'):
            raise RuntimeError('Tool failed: check Pro access, inputs and available weekly history.')
        value = result.get('structuredContent')
        if value is None:
            text = next((c.get('text') for c in result.get('content', []) if c.get('type') == 'text'), None)
            if not text:
                raise RuntimeError('Tool returned no structured result.')
            try:
                value = json.loads(text)
            except (ValueError, TypeError):
                raise RuntimeError('Tool did not return the expected JSON facts.') from None
        if not isinstance(value, dict) or value.get('error'):
            raise RuntimeError('Tool returned an access or data error.')
        return value


def add_oauth_arguments(parser):
    return client.add_oauth_arguments(parser)


def connect(server_url, strategy_id, remember=False, reauthorize=False, token_file=None, callback_port=client.DEFAULT_CALLBACK_PORT):
    server = client.https_url(server_url).rstrip('/')
    if not server.endswith('/mcp-readonly'):
        raise ValueError('Copy the read-only connection address, ending in /mcp-readonly; discovery cannot run tools.')
    token = client.authorize(server, remember=remember, reauthorize=reauthorize,
        token_file=token_file, callback_port=callback_port)
    session = Session(server, token)
    strategies = session.start().get('strategies', [])
    if not any(s.get('id') == strategy_id for s in strategies):
        raise ValueError('Select exactly one strategy ID returned by your account.')
    return session


def connect_from_args(server_url, strategy_id, args):
    return connect(server_url, strategy_id, remember=args.remember, reauthorize=args.reauthorize,
        token_file=args.token_file, callback_port=args.callback_port)


def risk_flag(probability):
    """Example policy, not a safe-risk guarantee. Input/output probabilities are percent."""
    if isinstance(probability, bool) or not isinstance(probability, (int, float)) or not math.isfinite(probability) or not 0 <= probability <= 100:
        raise ValueError('A valid probability in percent is required; missing data is not a pass.')
    return 'above_5_percent' if probability > 5 else 'elevated_1_to_5_percent' if probability >= 1 else 'below_1_percent_not_a_guarantee'


def risk_report(session, strategy_id, year, equity, risk_pct):
    ruin = session.call('calculate_risk_of_ruin', {'strategy_id': strategy_id, 'year': year,
        'risk_pct': risk_pct, 'ruin_pct': 50, 'trades': 100, 'seed': 42, 'include_risk_curve': True})
    forecast = session.call('run_monte_carlo', {'strategy_id': strategy_id, 'history_year': year,
        'starting_equity': equity, 'weeks': 52, 'simulations': 1000, 'seed': 42, 'ruin_drawdown_pct': 50})
    return {'trade_ruin': ruin, 'weekly_bootstrap': forecast,
        'flags': {'trade_ruin': risk_flag(ruin.get('ruin_probability')),
                  'weekly_peak_drawdown': risk_flag(forecast.get('probability_of_ruin_pct'))},
        'notice': 'These two ruin definitions differ. Advisory only: no orders are blocked or placed.'}


def review_facts(session, strategy_id, year, week):
    raw = session.call('get_weekly_review', {'strategy_id': strategy_id, 'year': year, 'week_number': week})
    review = raw.get('review')
    if not isinstance(review, dict):
        raise RuntimeError('No weekly review is available.')
    # Explicit provider payload: no names, money, IDs, free-text flags/priorities, or notes.
    numeric = {}
    for field in ('year', 'week', 'trades', 'win_rate_pct', 'loss_streak_weeks'):
        value = review.get(field)
        if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value):
            numeric[field] = value
    adherence = review.get('adherence') or {}
    numeric['adherence'] = {k: v for k in ('according_to_plan', 'according_to_strategy', 'total')
        if isinstance((v := adherence.get(k)), (int, float)) and not isinstance(v, bool) and math.isfinite(v)}
    numeric['target_hit'] = review.get('target_hit') if isinstance(review.get('target_hit'), bool) else None
    peak = review.get('drawdown_from_peak')
    numeric['below_yearly_profit_peak'] = (peak > 0 if isinstance(peak, (int, float))
        and not isinstance(peak, bool) and math.isfinite(peak) else None)
    return numeric
