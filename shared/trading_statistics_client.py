#!/usr/bin/env python3
"""Python 3.10+ read-only MCP example. No third-party dependencies.

First run with remembered sign-in:
  python trading_statistics_client.py --server-url "COPIED_MCP_URL" --remember
Later runs with the same options renew the saved grant without opening a browser.

Use --reauthorize if the grant expired or was revoked. Use --forget to delete the
local credential; that does not revoke the online grant. The strategy result is
private account data: do not paste it into public chat.
"""
import argparse
import base64
import contextlib
import hashlib
import json
import os
from pathlib import Path
import secrets
import sys
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlencode, urlparse
from urllib.request import Request, urlopen

DEFAULT_CALLBACK_PORT = 8765
TOKEN_FILE_VERSION = 1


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


def discover_oauth(server_url):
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
    return metadata


def default_token_file(server_url):
    """One server-specific file in the current OS user's private data directory."""
    if os.name == 'nt':
        base = Path(os.environ.get('LOCALAPPDATA', Path.home() / 'AppData' / 'Local'))
    else:
        base = Path(os.environ.get('XDG_DATA_HOME', Path.home() / '.local' / 'share'))
    digest = hashlib.sha256(server_url.encode('utf-8')).hexdigest()[:16]
    return base / 'TradingStatistics' / f'oauth-{digest}.json'


def token_file_for(server_url, token_file=None):
    return Path(token_file).expanduser() if token_file else default_token_file(server_url)


def _valid_saved(value, server_url):
    if not isinstance(value, dict) or value.get('version') != TOKEN_FILE_VERSION or value.get('server_url') != server_url:
        raise ValueError('The saved sign-in does not match this server. Use --forget, then sign in again.')
    for key, limit in (('client_id', 1024), ('refresh_token', 8192)):
        if not isinstance(value.get(key), str) or not value[key] or len(value[key]) > limit:
            raise ValueError('The saved sign-in is invalid. Use --reauthorize to replace it.')
    redirect = urlparse(value.get('redirect_uri', ''))
    if (redirect.scheme != 'http' or redirect.hostname != '127.0.0.1' or redirect.path != '/callback'
            or redirect.username or redirect.password or redirect.query or redirect.fragment or not redirect.port):
        raise ValueError('The saved callback is invalid. Use --reauthorize to replace it.')
    return value


def _read_saved(path, server_url):
    if not path.exists():
        return None
    if path.stat().st_size > 32_768:
        raise ValueError('The saved sign-in file is too large. Use --forget, then sign in again.')
    with path.open('r', encoding='utf-8') as handle:
        return _valid_saved(json.load(handle), server_url)


def _restrict_private_file(path):
    # Windows profiles normally restrict this file to the current user. POSIX
    # permissions are enforced explicitly. Never install a credential world-readable.
    os.chmod(path, 0o600)
    if os.name != 'nt' and path.stat().st_mode & 0o077:
        raise OSError('Could not restrict saved sign-in permissions.')


def _write_saved(path, record):
    """Atomically persist the rotated refresh token, never access/ID tokens."""
    _valid_saved(record, record.get('server_url', ''))
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if os.name != 'nt':
        os.chmod(path.parent, 0o700)
    temporary = path.with_name(f'.{path.name}.{os.getpid()}.{secrets.token_hex(6)}.tmp')
    descriptor = None
    try:
        descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descriptor, 'w', encoding='utf-8') as handle:
            descriptor = None
            json.dump(record, handle, separators=(',', ':'))
            handle.flush()
            os.fsync(handle.fileno())
        _restrict_private_file(temporary)
        os.replace(temporary, path)
        _restrict_private_file(path)
    except Exception:
        with contextlib.suppress(OSError):
            temporary.unlink()
        with contextlib.suppress(OSError):
            path.unlink()
        raise
    finally:
        if descriptor is not None:
            os.close(descriptor)


@contextlib.contextmanager
def _token_lock(path):
    """Prevent two scheduled processes from rotating one refresh token together."""
    # The lock is taken before _write_saved, so create the directory here too.
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if os.name != 'nt':
        os.chmod(path.parent, 0o700)
    lock_path = path.with_suffix(path.suffix + '.lock')
    deadline = time.monotonic() + 15
    descriptor = None
    while descriptor is None:
        try:
            descriptor = os.open(lock_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            os.write(descriptor, str(os.getpid()).encode('ascii'))
        except FileExistsError:
            try:
                if time.time() - lock_path.stat().st_mtime > 300:
                    lock_path.unlink()
                    continue
            except FileNotFoundError:
                continue
            if time.monotonic() >= deadline:
                raise RuntimeError('Another process is renewing this sign-in. Try again shortly.') from None
            time.sleep(0.1)
    try:
        yield
    finally:
        os.close(descriptor)
        with contextlib.suppress(OSError):
            lock_path.unlink()


def forget_saved_authorization(server_url, token_file=None):
    server = https_url(server_url).rstrip('/')
    path = token_file_for(server, token_file)
    with _token_lock(path):
        if not path.exists():
            return False
        path.unlink()
        return True


def _browser_authorization(metadata, remember, redirect_uri, client_id=None):
    verifier, challenge = pkce_pair()
    state = secrets.token_urlsafe(32)
    result = {}
    parsed = urlparse(redirect_uri)
    requested_port = parsed.port

    class Callback(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass  # Callback query includes the code; never log it.

        def do_GET(self):
            try:
                result['code'] = validate_callback(self.path, state)
                message, status = b'Sign-in complete. Return to your terminal.', 200
            except (ValueError, RuntimeError) as exc:
                message, status = str(exc).encode(), 400
                if isinstance(exc, RuntimeError):
                    result['error'] = str(exc)
            self.send_response(status)
            self.send_header('Content-Type', 'text/plain; charset=utf-8')
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            self.wfile.write(message)

    with HTTPServer(('127.0.0.1', requested_port), Callback) as listener:
        listener.timeout = 1
        actual_redirect = f'http://127.0.0.1:{listener.server_port}/callback'
        if requested_port != 0 and actual_redirect != redirect_uri:
            raise RuntimeError('The saved callback port is unavailable. Use --reauthorize with --callback-port.')
        redirect_uri = actual_redirect
        if client_id is None:
            registration, _ = request_json(metadata['registration_endpoint'], {
                'client_name': 'Trading Statistics Python Example',
                'redirect_uris': [redirect_uri],
                'grant_types': ['authorization_code', 'refresh_token'] if remember else ['authorization_code'],
                'response_types': ['code'], 'token_endpoint_auth_method': 'none',
            })
            client_id = registration['client_id']
        scope = 'openid email profile offline_access' if remember else 'openid email profile'
        params = {'client_id': client_id, 'redirect_uri': redirect_uri,
                  'response_type': 'code', 'scope': scope, 'state': state,
                  'code_challenge': challenge, 'code_challenge_method': 'S256'}
        print('Opening your browser. Sign in and approve this read-only example.')
        if not webbrowser.open(metadata['authorization_endpoint'] + '?' + urlencode(params)):
            raise RuntimeError('No browser could be opened. Run on a computer with a default browser.')
        deadline = time.monotonic() + 180
        while not result and time.monotonic() < deadline:
            listener.handle_request()
        if not result:
            raise RuntimeError('Sign-in timed out. Run again and complete consent within three minutes.')
        if 'error' in result:
            raise RuntimeError(result['error'])
    token, _ = request_json(metadata['token_endpoint'], {
        'grant_type': 'authorization_code', 'client_id': client_id,
        'redirect_uri': redirect_uri, 'code': result['code'], 'code_verifier': verifier,
    }, form=True)
    if not token.get('access_token'):
        raise RuntimeError('Token exchange did not return access.')
    if remember and not token.get('refresh_token'):
        raise RuntimeError('The provider did not return a renewable sign-in. Run without --remember or try again.')
    return token['access_token'], client_id, token.get('refresh_token')


def authorize(server_url, remember=False, reauthorize=False, token_file=None, callback_port=DEFAULT_CALLBACK_PORT):
    """Return an access token; only an opted-in refresh credential touches disk."""
    server = https_url(server_url).rstrip('/')
    remember = bool(remember or reauthorize or token_file)
    path = token_file_for(server, token_file)
    metadata = discover_oauth(server)

    if remember and not reauthorize and path.exists():
        # A scheduled run must never silently open a browser when renewal fails.
        with _token_lock(path):
            saved = _read_saved(path, server)
            try:
                token, _ = request_json(metadata['token_endpoint'], {
                    'grant_type': 'refresh_token', 'refresh_token': saved['refresh_token'],
                    'client_id': saved['client_id'],
                }, form=True)
            except RuntimeError:
                raise RuntimeError('Saved sign-in could not be renewed. Run once with --reauthorize; no browser was opened automatically.') from None
            if not token.get('access_token'):
                raise RuntimeError('Renewal returned no access. Run once with --reauthorize.')
            rotated = token.get('refresh_token') or saved['refresh_token']
            _write_saved(path, {'version': TOKEN_FILE_VERSION, 'server_url': server,
                'client_id': saved['client_id'], 'redirect_uri': saved['redirect_uri'], 'refresh_token': rotated})
            return token['access_token']

    saved = _read_saved(path, server) if remember and path.exists() else None
    if saved:
        redirect_uri = saved['redirect_uri']
        client_id = saved['client_id']
    else:
        if not isinstance(callback_port, int) or isinstance(callback_port, bool) or not 1 <= callback_port <= 65535:
            raise ValueError('Choose a callback port from 1 to 65535.')
        redirect_uri = f'http://127.0.0.1:{callback_port if remember else 0}/callback'
        client_id = None
    access, client_id, refresh = _browser_authorization(metadata, remember, redirect_uri, client_id)
    if remember:
        with _token_lock(path):
            _write_saved(path, {'version': TOKEN_FILE_VERSION, 'server_url': server,
                'client_id': client_id, 'redirect_uri': redirect_uri, 'refresh_token': refresh})
    return access


def add_oauth_arguments(parser):
    parser.add_argument('--remember', action='store_true', help='Opt in to a private local refresh credential for browser-free later runs.')
    parser.add_argument('--reauthorize', action='store_true', help='Replace an expired or revoked remembered grant through browser consent.')
    parser.add_argument('--token-file', help='Optional custom credential path; implies --remember. Keep it outside shared folders.')
    parser.add_argument('--callback-port', type=int, default=DEFAULT_CALLBACK_PORT, help='Loopback port for a new remembered sign-in (default: 8765).')


def authorize_from_args(server_url, args):
    return authorize(server_url, remember=args.remember, reauthorize=args.reauthorize,
        token_file=args.token_file, callback_port=args.callback_port)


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
                                     'clientInfo': {'name': 'trading-statistics-python', 'version': '1.1'}}, 1)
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
    parser.add_argument('--forget', action='store_true', help='Delete this server’s local credential; online grant revocation is separate.')
    add_oauth_arguments(parser)
    args = parser.parse_args()
    try:
        server = https_url(args.server_url).rstrip('/')
        if args.forget:
            removed = forget_saved_authorization(server, args.token_file)
            print('Local sign-in removed.' if removed else 'No local sign-in was saved for this server.')
            print('This does not revoke the online grant; use your provider’s authorization controls where available.')
            return 0
        token = authorize_from_args(server, args)
        result = read_strategies(server, token)
        print('Strategy read succeeded. Private account data follows (tokens are never printed):')
        print(json.dumps(result, indent=2, ensure_ascii=False))
        if args.remember or args.reauthorize or args.token_file:
            print('Renewable sign-in saved locally. Later runs with the same options need no browser while the grant remains valid.')
        return 0
    except (ValueError, RuntimeError, KeyError, TimeoutError, OSError, json.JSONDecodeError) as exc:
        print(f'Connection failed: {exc}', file=sys.stderr)
        print('Check the server URL, approval, network and account limits. Tokens are never printed.', file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print('\nCancelled. Tokens were not printed.', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
