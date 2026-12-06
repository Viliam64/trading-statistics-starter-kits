#!/usr/bin/env python3
"""Python 3.10+ read-only MCP example. No third-party dependencies.

Run: python trading_statistics_client.py --server-url "COPIED_MCP_URL"
A browser opens for sign-in and consent. Tokens stay in memory for this run.
The strategy result is private account data: do not paste it into public chat.
"""
import argparse
import base64
import hashlib
import json
import secrets
import sys
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlencode, urlparse
from urllib.request import Request, urlopen


def pkce_pair():
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode('ascii')).digest()).decode().rstrip('=')
    return verifier, challenge


def https_url(value):
    parsed = urlparse(value)
    if parsed.scheme != 'https' or not parsed.hostname or parsed.username or parsed.password or parsed.fragment:
        raise ValueError('Use an HTTPS server URL without credentials or a fragment.')
    return value


def request_json(url, payload=None, headers=None, form=False):
    headers = dict(headers or {})
    data = None
    if payload is not None:
        data = urlencode(payload).encode() if form else json.dumps(payload).encode()
        headers['Content-Type'] = 'application/x-www-form-urlencoded' if form else 'application/json'
    try:
        with urlopen(Request(url, data=data, headers=headers), timeout=30) as response:
            if response.headers.get('Content-Type', '').startswith('text/event-stream'):
                # Read one bounded MCP response, not an indefinitely open SSE stream.
                chunks = []
                for _ in range(10000):
                    line = response.readline(65536).decode('utf-8').rstrip('\r\n')
                    if not line and chunks:
                        return json.loads('\n'.join(chunks)), dict(response.headers)
                    if line.startswith('data:'):
                        chunks.append(line[5:].lstrip())
                    if not line and not chunks:
                        continue
                raise RuntimeError('No bounded MCP event response received.')
            body = response.read(2_000_000)
            return (json.loads(body) if body else None), dict(response.headers)
    except HTTPError as exc:
        # Never print HTTP bodies: they can contain tokens or private data.
        raise RuntimeError(f'Request failed (HTTP {exc.code}). Check sign-in, account limits, and the server URL.') from None
    except URLError:
        raise RuntimeError('Cannot reach the service. Check your connection and server URL.') from None


def validate_callback(path, state):
    parsed = urlparse(path)
    query = parse_qs(parsed.query)
    supplied = query.get('state', [])
    if parsed.path != '/callback' or len(supplied) != 1 or not secrets.compare_digest(supplied[0], state):
        raise ValueError('Invalid callback state; authorization was not accepted.')
    if 'error' in query:
        raise RuntimeError('Authorization was declined or failed. Run again to retry.')
    codes = query.get('code', [])
    if len(codes) != 1 or not codes[0]:
        raise ValueError('The callback did not contain an authorization code.')
    return codes[0]


def authorize(server_url, timeout=180):
    resource, _ = request_json(server_url.rstrip('/') + '/.well-known/oauth-protected-resource')
    issuers = resource.get('authorization_servers', [])
    if not issuers:
        raise RuntimeError('No OAuth authorization server was advertised.')
    issuer = https_url(issuers[0]).rstrip('/')
    metadata, _ = request_json(issuer + '/.well-known/openid-configuration')
    if metadata.get('issuer') != issuer:
        raise RuntimeError('OAuth discovery issuer mismatch.')
    for key in ('registration_endpoint', 'authorization_endpoint', 'token_endpoint'):
        https_url(metadata.get(key, ''))
    verifier, challenge = pkce_pair()
    state = secrets.token_urlsafe(32)
    result = {}

    class Callback(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass  # Callback query includes the code; never log it.

        def do_GET(self):
            try:
                result['code'] = validate_callback(self.path, state)
                message, status = b'Sign-in complete. Return to your terminal.', 200
            except (ValueError, RuntimeError) as exc:
                message, status = str(exc).encode(), 400
                # Ignore unrelated or forged callbacks; keep waiting for the real one.
                if isinstance(exc, RuntimeError):
                    result['error'] = str(exc)
            self.send_response(status)
            self.send_header('Content-Type', 'text/plain; charset=utf-8')
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            self.wfile.write(message)

    with HTTPServer(('127.0.0.1', 0), Callback) as listener:
        listener.timeout = 1
        redirect_uri = f'http://127.0.0.1:{listener.server_port}/callback'
        client, _ = request_json(metadata['registration_endpoint'], {
            'client_name': 'Trading Statistics Python Example',
            'redirect_uris': [redirect_uri], 'grant_types': ['authorization_code'],
            'response_types': ['code'], 'token_endpoint_auth_method': 'none',
        })
        params = {'client_id': client['client_id'], 'redirect_uri': redirect_uri,
                  'response_type': 'code', 'scope': 'openid email profile', 'state': state,
                  'code_challenge': challenge, 'code_challenge_method': 'S256'}
        print('Opening your browser. Sign in and approve this read-only example.')
        if not webbrowser.open(metadata['authorization_endpoint'] + '?' + urlencode(params)):
            raise RuntimeError('No browser could be opened. Run on a computer with a default browser.')
        deadline = time.monotonic() + timeout
        while not result and time.monotonic() < deadline:
            listener.handle_request()
        if not result:
            raise RuntimeError('Sign-in timed out. Run again and complete consent within three minutes.')
        if 'error' in result:
            raise RuntimeError(result['error'])
    token, _ = request_json(metadata['token_endpoint'], {
        'grant_type': 'authorization_code', 'client_id': client['client_id'],
        'redirect_uri': redirect_uri, 'code': result['code'], 'code_verifier': verifier,
    }, form=True)
    if not token.get('access_token'):
        raise RuntimeError('Token exchange did not return access.')
    return token['access_token']


def read_strategies(server_url, token):
    headers = {'Authorization': 'Bearer ' + token, 'Accept': 'application/json, text/event-stream'}

    def rpc(method, params=None, request_id=None):
        payload = {'jsonrpc': '2.0', 'method': method}
        if params is not None:
            payload['params'] = params
        if request_id is not None:
            payload['id'] = request_id
        message, response_headers = request_json(server_url, payload, headers)
        session_id = next((v for k, v in response_headers.items() if k.lower() == 'mcp-session-id'), None)
        if session_id:
            headers['Mcp-Session-Id'] = session_id
        if message and 'error' in message:
            raise RuntimeError('MCP rejected the request. Check client compatibility and account access.')
        return message

    initialized = rpc('initialize', {'protocolVersion': '2025-03-26', 'capabilities': {},
                                    'clientInfo': {'name': 'trading-statistics-python', 'version': '1.0'}}, 1)
    headers['MCP-Protocol-Version'] = initialized['result']['protocolVersion']
    rpc('notifications/initialized')
    catalog = rpc('tools/list', {}, 2)
    if not any(tool['name'] == 'list_strategies' for tool in catalog['result']['tools']):
        raise RuntimeError('The strategy read tool is not available to this client.')
    result = rpc('tools/call', {'name': 'list_strategies', 'arguments': {}}, 3)['result']
    if result.get('isError'):
        raise RuntimeError('Strategy read failed. Check your account access or monthly usage limit.')
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--server-url', required=True, help='Paste the connection URL copied from the app.')
    args = parser.parse_args()
    try:
        server = https_url(args.server_url).rstrip('/')
        token = authorize(server)
        result = read_strategies(server, token)
        print('Strategy read succeeded. Private account data follows (tokens are never printed):')
        print(json.dumps(result, indent=2, ensure_ascii=False))
        return 0
    except (ValueError, RuntimeError, KeyError, TimeoutError, OSError):
        print('Connection failed. Check the server URL, browser approval, network and account limits. No credentials were saved.', file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print('\nCancelled. No credentials were saved.', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
