"""Authorization tests call the repository directly, bypassing all UI widgets."""

import unittest
from unittest.mock import Mock

from repository import SupabaseRepository


ISSUER = 'https://identity.example'
SUBJECT = 'admin-123'
EVENT_ID = '11111111-1111-4111-8111-111111111111'
REQUEST_ID = '22222222-2222-4222-8222-222222222222'


def repo_for(principal, allowed=None):
    repository = SupabaseRepository(
        'https://example.supabase.co', 'server-test-key', 'installation-1',
        lambda: principal, {(ISSUER, SUBJECT)} if allowed is None else allowed,
    )
    repository._request = Mock(return_value={'status': 'pending'})
    return repository


class AuthorizationTests(unittest.TestCase):
    def test_unauthenticated_user_cannot_submit_directly(self):
        repository = repo_for({'iss': ISSUER, 'sub': SUBJECT, 'is_logged_in': False})
        with self.assertRaises(PermissionError):
            repository.submit_command('START', {'event_id': EVENT_ID, 'request_id': REQUEST_ID}, SUBJECT)
        repository._request.assert_not_called()

    def test_unlisted_subject_cannot_impersonate_admin(self):
        repository = repo_for({'iss': ISSUER, 'sub': 'viewer', 'is_logged_in': True})
        with self.assertRaises(PermissionError):
            repository.submit_command('START', {'event_id': EVENT_ID, 'request_id': REQUEST_ID}, SUBJECT)
        repository._request.assert_not_called()

    def test_matching_subject_with_untrusted_issuer_is_rejected(self):
        repository = repo_for({'iss': 'https://untrusted.example', 'sub': SUBJECT, 'is_logged_in': True})
        with self.assertRaises(PermissionError):
            repository.submit_command('STOP', {'event_id': EVENT_ID, 'request_id': REQUEST_ID}, SUBJECT)
        repository._request.assert_not_called()

    def test_allowed_identity_cannot_claim_another_subject(self):
        repository = repo_for({'iss': ISSUER, 'sub': SUBJECT, 'is_logged_in': True})
        with self.assertRaises(PermissionError):
            repository.submit_command('START', {'event_id': EVENT_ID, 'request_id': REQUEST_ID}, 'someone-else')
        repository._request.assert_not_called()

    def test_invalid_action_cannot_reach_network(self):
        repository = repo_for({'iss': ISSUER, 'sub': SUBJECT, 'is_logged_in': True})
        with self.assertRaises(ValueError):
            repository.submit_command('DELETE', {'event_id': EVENT_ID, 'request_id': REQUEST_ID}, SUBJECT)
        repository._request.assert_not_called()

    def test_bad_event_id_cannot_reach_network(self):
        repository = repo_for({'iss': ISSUER, 'sub': SUBJECT, 'is_logged_in': True})
        with self.assertRaises((ValueError, TypeError)):
            repository.submit_command('START', {'event_id': 'not-an-id', 'request_id': REQUEST_ID}, SUBJECT)
        repository._request.assert_not_called()

    def test_bad_request_id_cannot_reach_network(self):
        repository = repo_for({'iss': ISSUER, 'sub': SUBJECT, 'is_logged_in': True})
        with self.assertRaises((ValueError, TypeError)):
            repository.submit_command('START', {'event_id': EVENT_ID, 'request_id': 'invalid'}, SUBJECT)
        repository._request.assert_not_called()

    def test_retries_preserve_idempotency_key(self):
        repository = repo_for({'iss': ISSUER, 'sub': SUBJECT, 'is_logged_in': True})
        payload = {'event_id': EVENT_ID, 'request_id': REQUEST_ID}
        repository.submit_command('START', payload, SUBJECT)
        repository.submit_command('START', payload, SUBJECT)
        self.assertEqual(repository._request.call_count, 2)
        for call in repository._request.call_args_list:
            self.assertEqual(call.args[:2], ('POST', '/rpc/dashboard_submit_command'))
            self.assertEqual(call.kwargs['body']['p_command_id'], REQUEST_ID)

    def test_admin_permission_is_checked_again_at_each_call(self):
        principal = {'iss': ISSUER, 'sub': SUBJECT, 'is_logged_in': True}
        repository = repo_for(principal)
        repository.submit_command('START', {'event_id': EVENT_ID, 'request_id': REQUEST_ID}, SUBJECT)
        self.assertEqual(repository._request.call_count, 1)
        principal['is_logged_in'] = False
        with self.assertRaises(PermissionError):
            repository.submit_command('STOP', {'event_id': EVENT_ID, 'request_id': REQUEST_ID}, SUBJECT)
        self.assertEqual(repository._request.call_count, 1)

    def test_public_prediction_fields_are_allowlisted(self):
        repository = repo_for({'iss': ISSUER, 'sub': SUBJECT, 'is_logged_in': True})
        repository._request.return_value = [{'payload': {
            'prediction_id': 'p', 'private_note': 'not for viewers',
            'results': [{'kart_id': '1', 'driver_name': 'secret'}],
            'pairs': [{'kart_a': '1', 'kart_b': '2', 'secret': 'hidden'}],
        }, 'updated_at': '2026-11-30T00:00:00Z'}]
        prediction = repository.list_predictions()[0]
        self.assertNotIn('private_note', prediction)
        self.assertNotIn('driver_name', prediction['results'][0])
        self.assertNotIn('secret', prediction['pairs'][0])


if __name__ == '__main__':
    unittest.main()
