"""Tests UI states without requiring a real Supabase project."""

import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, Mock, patch

from repository import SupabaseRepository
from ui import collector_status, format_time, latest_prediction, render_admin, render_comparison, render_ranking, render_sessions, submitted_command_id


class UIStateTests(unittest.TestCase):
    def test_utc_time_is_displayed_in_warsaw(self):
        self.assertEqual(format_time('2026-11-23T18:00:00Z'), '23.11.2026 19:00:00')

    def test_naive_time_is_not_presented_as_local_time(self):
        self.assertEqual(format_time('2026-11-23T18:00:00'), 'Nieznana strefa czasu')

    def test_stale_heartbeat_cannot_be_reported_as_recording(self):
        stale = (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat()
        self.assertEqual(collector_status({'observed_at': stale, 'status': 'RECORDING'}, []),
                         'Brak aktualnego kontaktu z kolektorem')

    def test_pending_start_waits_for_actual_acknowledgement(self):
        now = datetime.now(timezone.utc).isoformat()
        status = {'observed_at': now, 'status': 'IDLE'}
        self.assertEqual(collector_status(status, [{'type': 'START', 'status': 'pending'}]),
                         'Oczekuje na kolektor')

    def test_expired_pending_start_waits_for_reconciliation(self):
        past = (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat()
        state = collector_status({}, [{'type': 'START', 'status': 'pending', 'expires_at': past}])
        self.assertIn('oczekuje na uzgodnienie', state)

    def test_stop_reuses_command_returned_by_server(self):
        payload = {'request_id': '22222222-2222-4222-8222-222222222222',
                   'event_id': '11111111-1111-4111-8111-111111111111'}
        existing = '33333333-3333-4333-8333-333333333333'
        response = {'id': existing, 'status': 'pending', 'type': 'STOP', 'event_id': payload['event_id']}
        self.assertEqual(submitted_command_id('STOP', payload, response), existing)

    def test_prediction_filter_does_not_substitute_another_configuration(self):
        data = [{'configuration': 'outdoor', 'direction': 'normal', 'run_type': 'race',
                 'as_of': '2026-11-23T18:00:00Z', 'results': []}]
        self.assertIsNone(latest_prediction(data, 'indoor', 'normal', 'race'))

    def test_empty_ranking_is_rendered(self):
        with patch('ui.st') as st:
            render_ranking(None)
            self.assertIn('Brak prognozy', st.info.call_args.args[0])

    def test_empty_comparison_is_rendered(self):
        with patch('ui.st') as st:
            render_comparison(None)
            self.assertIn('Porównanie pojawi', st.info.call_args.args[0])

    def test_empty_sessions_are_rendered(self):
        with patch('ui.st') as st:
            render_sessions([])
            self.assertIn('Nie zapisano jeszcze sesji', st.info.call_args.args[0])

    def test_viewer_never_submits_commands(self):
        repo = Mock()
        with patch('ui.st'):
            render_admin(repo, False, 'viewer')
        repo.submit_command.assert_not_called()
        repo.submit_correction.assert_not_called()
        repo.get_collector_status.assert_not_called()

    def test_start_uses_valid_payload_and_reuses_request_after_unknown_result(self):
        repo = Mock(connected=True)
        repo.get_collector_status.return_value = {'observed_at': datetime.now(timezone.utc).isoformat(), 'status': 'IDLE'}
        repo.list_commands.return_value = []
        calls = []
        def send(action, payload, subject):
            calls.append(payload['request_id'])
            if len(calls) == 1:
                raise OSError('timeout')
            return {'status': 'pending', 'id': payload['request_id'], 'type': action,
                    'event_id': payload['event_id']}
        repo.submit_command.side_effect = send
        with patch('ui.st', new_callable=MagicMock) as st:
            st.session_state = {}
            st.text_input.side_effect = ['Runda testowa', '', 'Runda testowa', '']
            st.selectbox.side_effect = ['indoor', 'normal', 'indoor', 'normal']
            st.form_submit_button.return_value = True
            st.button.return_value = False
            render_admin(repo, True, 'admin-123')
            render_admin(repo, True, 'admin-123')
        self.assertEqual(repo.submit_command.call_count, 2)
        first, second = (call.args for call in repo.submit_command.call_args_list)
        self.assertEqual(first[0], 'START')
        self.assertEqual(first[1]['request_id'], second[1]['request_id'])
        self.assertEqual(first[1]['event_id'], second[1]['event_id'])
        self.assertEqual(first[1]['details']['configuration'], 'indoor')

    def test_start_view_and_real_repository_payload_contract(self):
        repo = SupabaseRepository('https://example.supabase.co', 'secret', 'install-1',
                                  lambda: {'iss': 'https://issuer', 'sub': 'admin', 'is_logged_in': True},
                                  {('https://issuer', 'admin')})
        heartbeat = datetime.now(timezone.utc).isoformat()
        def request(method, path, **kwargs):
            if path == '/collector_status':
                return [{'payload': {'status': 'IDLE', 'observed_at': heartbeat}}]
            if path == '/commands':
                return []
            if path == '/collector_summaries':
                return []
            self.assertEqual(method, 'POST')
            self.assertEqual(path, '/rpc/dashboard_submit_command')
            self.assertEqual(kwargs['body']['p_type'], 'START')
            self.assertEqual(kwargs['body']['p_payload']['name'], 'Runda')
            return {'status': 'pending', 'id': kwargs['body']['p_command_id'],
                    'type': kwargs['body']['p_type'], 'event_id': kwargs['body']['p_event_id']}
        repo._request = Mock(side_effect=request)
        with patch('ui.st', new_callable=MagicMock) as st:
            st.session_state = {}
            st.text_input.side_effect = ['Runda', '']
            st.selectbox.side_effect = ['indoor', 'normal']
            st.form_submit_button.return_value = True
            st.button.return_value = False
            render_admin(repo, True, 'admin')
            st.error.assert_not_called()
        self.assertEqual(repo._request.call_count, 4)

    def test_pending_correction_does_not_change_recording_status(self):
        now = datetime.now(timezone.utc).isoformat()
        self.assertEqual(collector_status({'observed_at': now, 'status': 'RECORDING'},
                                         [{'type': 'CORRECT_SESSION', 'status': 'pending'}]), 'Nagrywa')

    def test_correction_uses_idempotent_identifier(self):
        session = {'session_id': '11111111-1111-4111-8111-111111111111',
                   'event_id': '22222222-2222-4222-8222-222222222222'}
        repo = Mock(connected=True)
        repo.get_collector_status.return_value = {'observed_at': datetime.now(timezone.utc).isoformat(), 'status': 'IDLE'}
        repo.list_commands.return_value = []
        repo.list_sessions.return_value = [session]
        repo.submit_correction.side_effect = OSError('timeout')
        with patch('ui.st', new_callable=MagicMock) as st:
            st.session_state = {}
            st.selectbox.side_effect = ['unknown', 'unknown', session['session_id'], 'indoor', 'normal', 'race'] * 2
            st.text_input.side_effect = ['', '', 'Organizator', '', '', 'Organizator']
            st.form_submit_button.side_effect = [False, True, False, True]
            st.button.return_value = False
            render_admin(repo, True, 'admin')
            render_admin(repo, True, 'admin')
        self.assertEqual(repo.submit_correction.call_count, 2)
        first, second = (call.args[0] for call in repo.submit_correction.call_args_list)
        self.assertEqual(first, second)
        self.assertEqual(first['event_id'], session['event_id'])
        self.assertEqual((first['configuration'], first['direction'], first['run_type'], first['reason']),
                         ('indoor', 'normal', 'race', 'Organizator'))

    def test_correction_requires_reason(self):
        session = {'session_id': '11111111-1111-4111-8111-111111111111',
                   'event_id': '22222222-2222-4222-8222-222222222222'}
        repo = Mock(connected=True)
        repo.get_collector_status.return_value = {'status': 'IDLE'}
        repo.list_commands.return_value = []
        repo.list_sessions.return_value = [session]
        with patch('ui.st', new_callable=MagicMock) as st:
            st.session_state = {}
            st.selectbox.side_effect = ['unknown', 'unknown', session['session_id'], 'indoor', 'normal', 'race']
            st.text_input.side_effect = ['', '', ' ']
            st.form_submit_button.side_effect = [False, True]
            st.button.return_value = False
            render_admin(repo, True, 'admin')
            st.error.assert_called_with('Podaj powód korekty.')
        repo.submit_correction.assert_not_called()


if __name__ == '__main__':
    unittest.main()
