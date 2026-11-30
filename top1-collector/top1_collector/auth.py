"""Short-lived Supabase user JWT with automatic in-memory refresh."""
import json
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen


class AuthenticationError(Exception):
    def __init__(self, message, status_code=None):
        super().__init__(message)
        self.status_code = status_code


class SupabasePasswordAuth:
    def __init__(self, url, api_key, email, password, timeout=8):
        parsed = urlsplit(url)
        if parsed.scheme != 'https' and not (parsed.scheme == 'http' and parsed.hostname in ('localhost', '127.0.0.1', '::1')):
            raise ValueError('Uwierzytelnianie wymaga HTTPS')
        if not parsed.netloc or parsed.username or parsed.password or parsed.query or parsed.fragment:
            raise ValueError('Nieprawidłowy adres usługi')
        if not all((api_key, email, password)):
            raise ValueError('Brak konfiguracji konta kolektora')
        self._url, self._key = url.rstrip('/') + '/auth/v1/token', api_key
        self._email, self._password, self._timeout = email, password, timeout
        self._token = self._refresh = None
        self._expires_at = 0.0

    def _exchange(self, grant, body):
        request = Request(self._url + '?' + urlencode({'grant_type': grant}),
                          data=json.dumps(body).encode('utf-8'), method='POST',
                          headers={'apikey': self._key, 'Content-Type': 'application/json',
                                   'Accept': 'application/json'})
        try:
            with urlopen(request, timeout=self._timeout) as response:
                data = json.load(response)
        except HTTPError as error:
            raise AuthenticationError(f'Błąd uwierzytelniania Supabase HTTP {error.code}', error.code) from None
        except (URLError, OSError, TimeoutError, ValueError):
            raise AuthenticationError('Nie udało się uwierzytelnić kolektora') from None
        try:
            token, refresh, lifetime = data['access_token'], data['refresh_token'], int(data['expires_in'])
            if not token or not refresh or lifetime <= 0:
                raise ValueError
        except (KeyError, TypeError, ValueError):
            raise AuthenticationError('Nieprawidłowa odpowiedź uwierzytelniania') from None
        self._token, self._refresh = token, refresh
        self._expires_at = time.monotonic() + max(1, lifetime - min(60, lifetime // 2))

    def __call__(self):
        if self._token and time.monotonic() < self._expires_at:
            return self._token
        if self._refresh:
            try:
                self._exchange('refresh_token', {'refresh_token': self._refresh})
                return self._token
            except AuthenticationError as error:
                if error.status_code not in (400, 401):
                    raise
                # A rotated or revoked refresh token can be reacquired with
                # the configured account after a transient restart/failure.
                self._refresh = None
        self._exchange('password', {'email': self._email, 'password': self._password})
        return self._token

    def invalidate(self):
        self._expires_at = 0.0
