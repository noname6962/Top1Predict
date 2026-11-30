"""Server-side access to published summaries and administrator commands."""

import json
import uuid
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen


class RepositoryError(Exception):
    pass


class UnavailableRepository:
    connected = False

    def _unavailable(self, *args, **kwargs):
        raise RepositoryError('Nie skonfigurowano połączenia z bazą danych.')

    list_predictions = list_sessions = get_collector_status = list_commands = submit_command = submit_correction = _unavailable


class SupabaseRepository:
    """Keep the Supabase service credential on the Streamlit server only."""

    connected = True

    def __init__(self, url, service_key, installation_id, principal_provider, allowed_principals, timeout=8):
        parsed = urlsplit(url)
        if parsed.scheme != 'https' and not (parsed.scheme == 'http' and parsed.hostname in ('localhost', '127.0.0.1', '::1')):
            raise ValueError('Supabase wymaga HTTPS poza lokalnym serwerem testowym')
        if not parsed.netloc or parsed.username or parsed.password or parsed.query or parsed.fragment:
            raise ValueError('Nieprawidłowy adres Supabase')
        if not service_key or not installation_id or not callable(principal_provider):
            raise ValueError('Brak konfiguracji repozytorium')
        self._url = url.rstrip('/') + '/rest/v1'
        self._key = service_key
        self.installation_id = installation_id
        self._principal_provider = principal_provider
        self._allowed = frozenset(allowed_principals)
        self._timeout = timeout

    def _request(self, method, path, query=None, body=None):
        url = self._url + path + ('?' + urlencode(query) if query else '')
        data = json.dumps(body).encode('utf-8') if body is not None else None
        headers = {'apikey': self._key, 'Content-Type': 'application/json', 'Accept': 'application/json'}
        # New Supabase secret keys are not JWTs and must not be sent as bearer tokens.
        if not self._key.startswith('sb_secret_'):
            headers['Authorization'] = 'Bearer ' + self._key
        request = Request(url, data=data, method=method, headers=headers)
        try:
            with urlopen(request, timeout=self._timeout) as response:
                raw = response.read()
        except HTTPError as error:
            raise RepositoryError(f'Błąd bazy danych HTTP {error.code}.') from None
        except (OSError, URLError, TimeoutError):
            raise RepositoryError('Nie można połączyć się z bazą danych.') from None
        try:
            return json.loads(raw) if raw else None
        except (ValueError, UnicodeDecodeError):
            raise RepositoryError('Baza zwróciła niepoprawną odpowiedź.') from None

    def _read_summaries(self, kind):
        result = self._request('GET', '/collector_summaries', query={
            'installation_id': 'eq.' + self.installation_id,
            'kind': 'eq.' + kind, 'select': 'payload,updated_at',
            'order': 'updated_at.desc', 'limit': '500',
        })
        if not isinstance(result, list):
            raise RepositoryError('Nieprawidłowy format podsumowań.')
        allowed = {
            'session': {'event_id', 'session_id', 'event_name', 'source_name', 'status', 'started_at',
                        'ended_at', 'partial_start', 'configuration', 'direction', 'run_type', 'configuration_source',
                        'boundary_quality', 'runs', 'laps_observed', 'laps_missing', 'laps_kart_uncertain'},
            'prediction': {'prediction_id', 'model_version', 'as_of', 'last_observation_at', 'configuration',
                           'direction', 'run_type', 'status', 'reference', 'interval'},
        }[kind]
        clean = []
        for row in result:
            if not isinstance(row, dict) or not isinstance(row.get('payload'), dict):
                continue
            payload = row['payload']
            item = {key: payload[key] for key in allowed if key in payload}
            item['published_at'] = row.get('updated_at')
            if kind == 'prediction':
                result_keys = {'kart_id', 'kart_number', 'sessions', 'drivers', 'switches', 'group_id',
                               'effect_s_per_lap', 'lower_s_per_lap', 'upper_s_per_lap', 'status', 'limited_quality_runs'}
                pair_keys = {'kart_a', 'kart_b', 'difference_s', 'lower_s', 'upper_s', 'group_id',
                             'common_drivers', 'comparisons'}
                results = payload.get('results') if isinstance(payload.get('results'), list) else []
                pairs = payload.get('pairs') if isinstance(payload.get('pairs'), list) else []
                item['results'] = [{k: v for k, v in value.items() if k in result_keys}
                                   for value in results if isinstance(value, dict)]
                item['pairs'] = [{k: v for k, v in value.items() if k in pair_keys}
                                 for value in pairs if isinstance(value, dict)]
            clean.append(item)
        return clean

    def list_predictions(self):
        return self._read_summaries('prediction')

    def list_sessions(self):
        return self._read_summaries('session')

    def get_collector_status(self):
        rows = self._request('GET', '/collector_status', query={
            'installation_id': 'eq.' + self.installation_id, 'select': 'payload,updated_at', 'limit': '1',
        })
        if not isinstance(rows, list):
            raise RepositoryError('Nieprawidłowy format statusu kolektora.')
        if not rows:
            return None
        payload = rows[0].get('payload')
        if not isinstance(payload, dict):
            raise RepositoryError('Nieprawidłowy status kolektora.')
        allowed = {'event_id', 'status', 'observed_at', 'last_source_at', 'last_lap_at', 'revision'}
        return {**{key: payload[key] for key in allowed if key in payload}, 'published_at': rows[0].get('updated_at')}

    def list_commands(self):
        rows = self._request('GET', '/commands', query={
            'installation_id': 'eq.' + self.installation_id,
            'select': 'id,event_id,type,status,created_at,expires_at,acknowledged_at',
            'order': 'created_at.desc', 'limit': '30',
        })
        if not isinstance(rows, list):
            raise RepositoryError('Nieprawidłowy format poleceń.')
        return rows

    def _authorize(self, subject):
        principal = self._principal_provider()
        if not isinstance(principal, dict) or not principal.get('is_logged_in'):
            raise PermissionError('Wymagane logowanie administratora.')
        identity = (principal.get('iss'), principal.get('sub'))
        if identity not in self._allowed or subject != identity[1]:
            raise PermissionError('Brak uprawnień administratora.')
        return identity

    def submit_command(self, action, payload, subject):
        issuer, verified_subject = self._authorize(subject)
        if action not in ('START', 'STOP') or not isinstance(payload, dict):
            raise ValueError('Nieprawidłowe polecenie.')
        try:
            event_id = str(uuid.UUID(str(payload['event_id'])))
            request_id = str(uuid.UUID(str(payload['request_id'])))
        except (KeyError, ValueError, TypeError, AttributeError):
            raise ValueError('Polecenie wymaga poprawnych event_id i request_id.') from None
        details = payload.get('details', {})
        if not isinstance(details, dict):
            raise ValueError('Szczegóły polecenia muszą być obiektem.')
        result = self._request('POST', '/rpc/dashboard_submit_command', body={
            'p_command_id': request_id, 'p_installation_id': self.installation_id,
            'p_event_id': event_id, 'p_type': action, 'p_payload': details,
            'p_actor_issuer': issuer, 'p_actor_subject': verified_subject,
        })
        if not isinstance(result, dict):
            raise RepositoryError('Baza zwróciła niepoprawne potwierdzenie polecenia.')
        return result

    def submit_correction(self, payload, subject):
        issuer, verified_subject = self._authorize(subject)
        if not isinstance(payload, dict):
            raise ValueError('Nieprawidłowa korekta')
        try:
            request_id = str(uuid.UUID(str(payload['request_id'])))
            event_id = str(uuid.UUID(str(payload['event_id'])))
            session_id = str(uuid.UUID(str(payload['session_id'])))
            configuration, direction, run_type = payload['configuration'], payload['direction'], payload['run_type']
            reason = payload['reason']
            if configuration not in ('indoor', 'outdoor', 'unknown') or direction not in ('normal', 'reverse', 'unknown') or run_type not in ('race', 'training', 'qualifying', 'unknown'):
                raise ValueError('Nieprawidłowe oznaczenie sesji')
            if not isinstance(reason, str) or not reason.strip() or len(reason) > 1000:
                raise ValueError('Podaj powód korekty')
        except (KeyError, TypeError, AttributeError):
            raise ValueError('Niepełna korekta sesji') from None
        result = self._request('POST', '/rpc/dashboard_submit_correction', body={
            'p_command_id': request_id, 'p_installation_id': self.installation_id,
            'p_event_id': event_id, 'p_session_id': session_id, 'p_configuration': configuration,
            'p_direction': direction, 'p_run_type': run_type, 'p_reason': reason.strip(),
            'p_actor_issuer': issuer, 'p_actor_subject': verified_subject,
        })
        if not isinstance(result, dict):
            raise RepositoryError('Nieprawidłowe potwierdzenie korekty')
        return result


def get_repository():
    import streamlit as st

    try:
        config = st.secrets['dashboard']
        issuer = config['admin_issuer']
        admins = config['admin_subjects']
        if isinstance(admins, str) or not isinstance(admins, (list, tuple)):
            raise ValueError('admin_subjects must be a list')
        def principal():
            return {'iss': st.user.get('iss'), 'sub': st.user.get('sub'),
                    'is_logged_in': st.user.is_logged_in}
        return SupabaseRepository(config['supabase_url'], config['supabase_service_key'],
                                  config['installation_id'], principal, {(issuer, sub) for sub in admins})
    except (KeyError, FileNotFoundError, ValueError):
        return UnavailableRepository()
