"""Streamlit views for TOP1 timing and performance summaries."""

from datetime import datetime, timezone
from zoneinfo import ZoneInfo
import math
import uuid

import pandas as pd
import streamlit as st


WARSAW = ZoneInfo('Europe/Warsaw')
TRACK_LABELS = {'indoor': 'Indoor', 'outdoor': 'Outdoor', 'unknown': 'Nieustalony'}
DIRECTION_LABELS = {'normal': 'Normal', 'reverse': 'Reverse', 'unknown': 'Nieustalony'}
TYPE_LABELS = {'race': 'Wyścig', 'training': 'Trening', 'qualifying': 'Kwalifikacje', 'unknown': 'Nieustalony'}


def format_time(value):
    if not value:
        return 'Brak danych'
    try:
        parsed = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            return 'Nieznana strefa czasu'
        return parsed.astimezone(WARSAW).strftime('%d.%m.%Y %H:%M:%S')
    except (TypeError, ValueError):
        return 'Nieprawidłowa data'


def signed(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return '—'
    return f'{value:+.3f}'


def latest_prediction(predictions, track, direction, run_type):
    candidates = [p for p in predictions if isinstance(p, dict)
                  and p.get('configuration') == track and p.get('direction') == direction
                  and p.get('run_type') == run_type]
    def key(item):
        try:
            value = datetime.fromisoformat(str(item.get('as_of', '')).replace('Z', '+00:00'))
            return value.timestamp() if value.tzinfo else float('-inf')
        except (TypeError, ValueError, OverflowError):
            return float('-inf')
    return max(candidates, key=key) if candidates else None


def prediction_summary(prediction):
    columns = st.columns(3)
    columns[0].metric('Prognoza', format_time(prediction.get('as_of')))
    columns[1].metric('Ostatnia obserwacja', format_time(prediction.get('last_observation_at')))
    columns[2].metric('Publikacja', format_time(prediction.get('published_at')))
    st.caption('Czas lokalny w Polsce. Różnice odnoszą się do średniej porównywalnej grupy gokartów.')


def render_ranking(prediction):
    st.subheader('Ranking gokartów')
    if not prediction:
        st.info('Brak prognozy dla wybranej konfiguracji. Ranking pojawi się po zebraniu i analizie danych.')
        return
    prediction_summary(prediction)
    if prediction.get('status') != 'ok':
        st.warning('Model nie wyznaczył wiarygodnego rankingu dla tych danych.')
    results = prediction.get('results') or []
    if not results:
        st.info('Brakuje porównywalnych przejazdów.')
        return
    st.caption('Wartość ujemna oznacza krótszy przewidywany czas okrążenia. Przedziały opisują niepewność modelu.')
    groups = {}
    for row in results:
        if isinstance(row, dict):
            groups.setdefault(str(row.get('group_id') or 'nieustalona'), []).append(row)
    for group_no, rows in enumerate(groups.values(), 1):
        if len(groups) > 1:
            st.markdown(f'**Grupa porównywalnych gokartów {group_no}**')
        rows = sorted(rows, key=lambda x: (not isinstance(x.get('effect_s_per_lap'), (int, float)),
                                            x.get('effect_s_per_lap') if isinstance(x.get('effect_s_per_lap'), (int, float)) else 0))
        formatted = []
        for row in rows:
            lower, upper = row.get('lower_s_per_lap'), row.get('upper_s_per_lap')
            interval = f'{signed(lower)} do {signed(upper)}' if signed(lower) != '—' and signed(upper) != '—' else '—'
            formatted.append({'Gokart': row.get('kart_number') or row.get('kart_id') or 'Nieznany',
                              'Różnica [s/okr.]': signed(row.get('effect_s_per_lap')),
                              'Przedział [s/okr.]': interval, 'Sesje': row.get('sessions', 0),
                              'Kierowcy': row.get('drivers', 0), 'Przesiadki': row.get('switches', 0),
                              'Status': 'Oszacowany' if row.get('status') == 'ok' else 'Za mało danych'})
        st.dataframe(pd.DataFrame(formatted), hide_index=True, use_container_width=True)


def render_comparison(prediction):
    st.subheader('Porównaj dwa gokarty')
    if not prediction or not prediction.get('results'):
        st.info('Porównanie pojawi się, gdy dostępne będą dane dla wybranej konfiguracji.')
        return
    rows = [r for r in prediction['results'] if isinstance(r, dict) and r.get('kart_id') is not None]
    options = [str(r['kart_id']) for r in rows]
    names = {str(r['kart_id']): str(r.get('kart_number') or r['kart_id']) for r in rows}
    if len(options) < 2:
        st.info('Do porównania potrzebne są co najmniej dwa gokarty.')
        return
    left, right = st.columns(2)
    a = left.selectbox('Gokart A', options, format_func=lambda x: names[x], key='comparison_a')
    b = right.selectbox('Gokart B', options, index=1, format_func=lambda x: names[x], key='comparison_b')
    if a == b:
        st.info('Wybierz dwa różne gokarty.')
        return
    pair = next((p for p in prediction.get('pairs', [])
                 if {str(p.get('kart_a')), str(p.get('kart_b'))} == {a, b}), None)
    if pair is None or prediction.get('status') != 'ok':
        st.warning('Dostępne dane nie pozwalają porównać tych gokartów.')
        return
    sign = 1 if str(pair['kart_a']) == a else -1
    delta = pair.get('difference_s')
    low, high = pair.get('lower_s'), pair.get('upper_s')
    if not all(isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x) for x in (delta, low, high)):
        st.warning('Brak pełnego przedziału porównania.')
        return
    if sign < 0:
        low, high = -high, -low
    st.metric(f'Gokart {names[a]} względem {names[b]}', f'{signed(sign * delta)} s/okr.')
    st.write(f'Przedział modelu: **{signed(low)} do {signed(high)} s/okr.**')
    if low <= 0 <= high:
        st.info('Przedział obejmuje zero. Dostępne dane nie rozstrzygają przewagi.')
    st.caption('Różnica uwzględnia kowariancję obu oszacowań. Wartości ujemne wskazują na krótszy czas gokarta A.')
    common = pair.get('common_drivers')
    comparisons = pair.get('comparisons')
    if common is not None or comparisons is not None:
        st.caption(f'Wspólni kierowcy: {common if common is not None else "brak danych"} · '
                   f'Porównania: {comparisons if comparisons is not None else "brak danych"}')


def render_sessions(sessions):
    st.subheader('Sesje')
    if not sessions:
        st.info('Nie zapisano jeszcze sesji.')
        return
    ordered = sorted((x for x in sessions if isinstance(x, dict)),
                     key=lambda x: str(x.get('started_at') or ''), reverse=True)
    for session in ordered:
        title = session.get('source_name') or 'Sesja bez nazwy'
        when = format_time(session.get('started_at'))
        with st.expander(f'{title} · {when}'):
            st.write(f"Status: **{session.get('status') or 'nieznany'}**")
            left, right = st.columns(2)
            left.metric('Kierowcy / przejazdy', session.get('runs', '—'))
            right.metric('Zapisane okrążenia', session.get('laps_observed', '—'))
            st.write(f"Luki: {session.get('laps_missing', 'brak danych')} · "
                     f"Niepewny gokart: {session.get('laps_kart_uncertain', 'brak danych')}")
            st.write(f"Tor: {TRACK_LABELS.get(session.get('configuration'), 'Nieustalony')} · "
                     f"Kierunek: {DIRECTION_LABELS.get(session.get('direction'), 'Nieustalony')}")
            if session.get('partial_start'):
                st.warning('Zapis rozpoczął się po starcie sesji.')
            if session.get('boundary_quality') == 'provisional':
                st.warning('Granica sesji wymaga sprawdzenia.')
            if session.get('prediction_id'):
                st.caption(f"Prognoza zapisana przed sesją: {session['prediction_id']}")


def collector_status(status, commands, stale_seconds=60):
    status = status or {}
    latest = next((command for command in commands if command.get('type') in ('START', 'STOP')), None)
    heartbeat = status.get('observed_at') if status else None
    age = None
    try:
        parsed = datetime.fromisoformat(str(heartbeat).replace('Z', '+00:00'))
        if parsed.tzinfo is not None:
            age = (datetime.now(timezone.utc) - parsed.astimezone(timezone.utc)).total_seconds()
    except (TypeError, ValueError):
        pass
    if latest and latest.get('status') == 'pending':
        try:
            expires = datetime.fromisoformat(str(latest.get('expires_at', '')).replace('Z', '+00:00'))
            if expires.tzinfo and expires <= datetime.now(timezone.utc):
                return 'Czas polecenia minął — oczekuje na uzgodnienie z kolektorem'
        except (TypeError, ValueError):
            pass
        return 'Oczekuje na kolektor' if latest.get('type') == 'START' else 'Oczekuje na zakończenie'
    if (latest and latest.get('type') == 'START' and latest.get('status') == 'applied'
            and (status.get('status') != 'RECORDING' or status.get('event_id') != latest.get('event_id'))):
        return 'Oczekuje na aktualizację stanu kolektora'
    if (latest and latest.get('type') == 'STOP' and latest.get('status') == 'applied'
            and status.get('status') == 'RECORDING' and status.get('event_id') == latest.get('event_id')):
        return 'Oczekuje na aktualizację stanu kolektora'
    if age is None or age > stale_seconds or age < -30:
        return 'Brak aktualnego kontaktu z kolektorem'
    if status.get('status') == 'RECORDING':
        return 'Nagrywa'
    return 'W gotowości'


def command_payload(action, details, event_id=None):
    """Keep request and event IDs stable when the outcome of a request is unknown."""
    key = 'top1_' + action.lower() + '_request'
    current = st.session_state.get(key)
    if not current or current['details'] != details or (event_id and current['event_id'] != event_id):
        current = {'request_id': str(uuid.uuid4()), 'event_id': event_id or str(uuid.uuid4()), 'details': details}
        st.session_state[key] = current
    return current


def submitted_command_id(action, payload, result):
    """Use the server-returned command ID, including an existing pending STOP."""
    if not isinstance(result, dict) or result.get('type') != action or str(result.get('event_id')) != payload['event_id']:
        raise ValueError('Nieprawidłowe potwierdzenie polecenia.')
    try:
        command_id = str(uuid.UUID(str(result['id'])))
    except (ValueError, KeyError, TypeError, AttributeError):
        raise ValueError('Nieprawidłowy identyfikator polecenia.') from None
    if action in ('START', 'CORRECT_SESSION') and command_id != payload['request_id']:
        raise ValueError('Potwierdzono inne polecenie.')
    if result.get('status') not in ('pending', 'applied', 'expired', 'failed', 'rejected'):
        raise ValueError('Nieprawidłowy status potwierdzenia.')
    return command_id


def render_admin(repo, is_admin, subject):
    st.subheader('Administracja zawodami')
    if not is_admin:
        st.info('Zaloguj się na konto administratora, aby sterować kolektorem.')
        return
    if not repo.connected:
        st.warning('Brak połączenia z usługą sterującą. Uruchomienie zawodów jest niedostępne.')
        return
    try:
        status = repo.get_collector_status() or {}
        commands = repo.list_commands()
    except Exception:
        st.error('Nie udało się pobrać aktualnego stanu kolektora.')
        return
    state = collector_status(status, commands)
    st.markdown(f'**Stan kolektora: {state}**')
    st.caption(f"Ostatni kontakt kolektora: {format_time(status.get('observed_at'))}")
    st.caption(f"Ostatni kontakt ze źródłem: {format_time(status.get('last_source_at'))}")
    st.caption(f"Ostatnie zapisane okrążenie: {format_time(status.get('last_lap_at'))}")
    waiting = st.session_state.get('top1_waiting_command')
    if waiting and any(command.get('id') == waiting for command in commands):
        st.session_state.pop('top1_waiting_command', None)
        waiting = None
    latest_recording_command = next((c for c in commands if c.get('type') in ('START', 'STOP')), None)
    pending = bool(waiting or (latest_recording_command and latest_recording_command.get('status') == 'pending')
                   or state == 'Oczekuje na aktualizację stanu kolektora')
    recording = status.get('status') == 'RECORDING'
    with st.form('start_event'):
        name = st.text_input('Nazwa zawodów')
        track = st.selectbox('Konfiguracja toru', ['unknown', 'indoor', 'outdoor'], format_func=lambda x: TRACK_LABELS[x])
        direction = st.selectbox('Kierunek jazdy', ['unknown', 'normal', 'reverse'], format_func=lambda x: DIRECTION_LABELS[x])
        source = st.text_input('Źródło ustawień', placeholder='np. komunikat organizatora')
        submit = st.form_submit_button('Rozpocznij zawody', disabled=pending or recording, type='primary')
        if submit:
            if not name.strip():
                st.error('Podaj nazwę zawodów.')
            else:
                try:
                    details = {'name': name.strip(), 'configuration': track,
                               'direction': direction, 'source': source.strip()}
                    payload = command_payload('START', details)
                    result = repo.submit_command('START', payload, subject)
                    st.session_state['top1_waiting_command'] = submitted_command_id('START', payload, result)
                    st.session_state.pop('top1_start_request', None)
                    st.rerun()
                except Exception:
                    st.error('Nie udało się wysłać polecenia. Sprawdź połączenie i uprawnienia.')
    if st.button('Zakończ zawody', disabled=pending or not recording or not status.get('event_id')):
        try:
            payload = command_payload('STOP', {}, status['event_id'])
            result = repo.submit_command('STOP', payload, subject)
            st.session_state['top1_waiting_command'] = submitted_command_id('STOP', payload, result)
            st.session_state.pop('top1_stop_request', None)
            st.rerun()
        except Exception:
            st.error('Nie udało się wysłać polecenia. Sprawdź połączenie i uprawnienia.')
    if commands:
        latest = commands[0]
        st.caption(f"Ostatnie polecenie: {latest.get('type', '—')} · {latest.get('status', '—')} · "
                   f"{format_time(latest.get('created_at'))}")
    st.subheader('Korekta ustawień sesji')
    correction_waiting = st.session_state.get('top1_waiting_correction')
    if correction_waiting:
        found = next((c for c in commands if c.get('id') == correction_waiting), None)
        if found:
            st.caption(f"Korekta: {found.get('status', '—')}")
            if found.get('status') != 'pending':
                st.session_state.pop('top1_waiting_correction', None)
        else:
            st.caption('Korekta oczekuje na potwierdzenie.')
    try:
        sessions = [s for s in repo.list_sessions() if s.get('session_id') and s.get('event_id')]
    except Exception:
        st.error('Nie udało się pobrać sesji do korekty.')
        return
    if not sessions:
        st.info('Brak zapisanych sesji do korekty.')
        return
    by_id = {str(s['session_id']): s for s in sessions}
    selected = st.selectbox('Sesja do korekty', list(by_id),
                            format_func=lambda x: f"{by_id[x].get('source_name') or 'Sesja'} · {format_time(by_id[x].get('started_at'))} · {x[:8]}")
    session = by_id[selected]
    with st.form('correct_session'):
        configurations = ['unknown', 'indoor', 'outdoor']
        directions = ['unknown', 'normal', 'reverse']
        types = ['unknown', 'race', 'training', 'qualifying']
        def current_index(options, value):
            return options.index(value) if value in options else 0
        configuration = st.selectbox('Poprawna konfiguracja', configurations,
            index=current_index(configurations, session.get('configuration')), format_func=lambda x: TRACK_LABELS[x])
        direction = st.selectbox('Poprawny kierunek', directions,
            index=current_index(directions, session.get('direction')), format_func=lambda x: DIRECTION_LABELS[x])
        run_type = st.selectbox('Rodzaj sesji', types,
            index=current_index(types, session.get('run_type')), format_func=lambda x: TYPE_LABELS[x])
        reason = st.text_input('Powód korekty', placeholder='np. komunikat organizatora')
        if st.form_submit_button('Zapisz korektę'):
            if not reason.strip():
                st.error('Podaj powód korekty.')
            else:
                details = {'session_id': selected, 'configuration': configuration, 'direction': direction,
                           'run_type': run_type, 'reason': reason.strip()}
                request = command_payload('CORRECT_SESSION', details, str(session['event_id']))
                payload = {'request_id': request['request_id'], 'event_id': request['event_id'], **details}
                try:
                    result = repo.submit_correction(payload, subject)
                    st.session_state['top1_waiting_correction'] = submitted_command_id('CORRECT_SESSION', payload, result)
                    st.session_state.pop('top1_correct_session_request', None)
                    st.rerun()
                except Exception:
                    st.error('Nie udało się wysłać korekty. Sprawdź połączenie i uprawnienia.')
