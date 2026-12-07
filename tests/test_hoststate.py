"""Тесты аутентификации и обработки ответов API ATX PiKVM."""

import os
import unittest
from unittest.mock import patch

import hoststate
import requests


class KvmdPowerTests(unittest.TestCase):
    """Проверки TOTP-аутентификации, TLS и обработки ошибок."""

    def test_sends_password_with_six_digit_totp_and_verifies_tls(self):
        response = {'result': {'leds': {'power': False}}}
        with (
            patch.dict(
                os.environ,
                {
                    'KVMD_USER': 'admin',
                    'KVMD_PASS': 'password',
                    'KVMD_SECRET': 'configured-secret',
                    'KVMD_CA_CERT': '/etc/ssl/kvmd-ca.pem',
                },
                clear=True,
            ),
            patch('hoststate.pyotp.TOTP') as totp,
            patch('hoststate.get_json', return_value=response) as get_json,
        ):
            totp.return_value.now.return_value = '123456'

            self.assertIs(hoststate.kvmd_power(), False)

        self.assertEqual(
            get_json.call_args.args[1],
            {
                'X-KVMD-User': 'admin',
                'X-KVMD-Passwd': 'password123456',
            },
        )
        self.assertEqual(
            get_json.call_args.kwargs['verify'],
            '/etc/ssl/kvmd-ca.pem',
        )

    def test_uses_system_trust_when_no_ca_file_is_configured(self):
        response = {'result': {'leds': {'power': True}}}
        with (
            patch.dict(
                os.environ,
                {
                    'KVMD_USER': 'admin',
                    'KVMD_PASS': 'password',
                    'KVMD_SECRET': 'configured-secret',
                },
                clear=True,
            ),
            patch('hoststate.pyotp.TOTP') as totp,
            patch('hoststate.get_json', return_value=response) as get_json,
        ):
            totp.return_value.now.return_value = '123456'

            self.assertIs(hoststate.kvmd_power(), True)

        self.assertIs(get_json.call_args.kwargs['verify'], True)

    def test_retries_once_with_fresh_totp_after_forbidden_response(self):
        forbidden_response = requests.Response()
        forbidden_response.status_code = 403
        forbidden = requests.HTTPError(response=forbidden_response)
        response = {'result': {'leds': {'power': True}}}

        with (
            patch.dict(
                os.environ,
                {
                    'KVMD_USER': 'admin',
                    'KVMD_PASS': 'password',
                    'KVMD_SECRET': 'configured-secret',
                },
                clear=True,
            ),
            patch('hoststate.pyotp.TOTP') as totp,
            patch(
                'hoststate.get_json',
                side_effect=[forbidden, response],
            ) as get_json,
        ):
            totp.return_value.now.side_effect = ['111111', '222222']

            self.assertIs(hoststate.kvmd_power(), True)

        self.assertEqual(get_json.call_count, 2)
        self.assertEqual(totp.return_value.now.call_count, 2)
        self.assertEqual(
            get_json.call_args_list[0].args[1]['X-KVMD-Passwd'],
            'password111111',
        )
        self.assertEqual(
            get_json.call_args_list[1].args[1]['X-KVMD-Passwd'],
            'password222222',
        )

    def test_does_not_retry_for_non_forbidden_http_error(self):
        unauthorized_response = requests.Response()
        unauthorized_response.status_code = 401
        unauthorized = requests.HTTPError(response=unauthorized_response)

        with (
            patch.dict(
                os.environ,
                {
                    'KVMD_USER': 'admin',
                    'KVMD_PASS': 'password',
                    'KVMD_SECRET': 'configured-secret',
                },
                clear=True,
            ),
            patch('hoststate.pyotp.TOTP') as totp,
            patch('hoststate.get_json', side_effect=unauthorized) as get_json,
        ):
            totp.return_value.now.return_value = '123456'

            self.assertIsNone(hoststate.kvmd_power())

        get_json.assert_called_once()
        totp.return_value.now.assert_called_once()

    def test_missing_totp_secret_skips_request(self):
        with (
            patch.dict(
                os.environ,
                {'KVMD_USER': 'admin', 'KVMD_PASS': 'password'},
                clear=True,
            ),
            patch('hoststate.get_json') as get_json,
        ):
            self.assertIsNone(hoststate.kvmd_power())

        get_json.assert_not_called()

    def test_rejects_weak_totp_secret(self):
        with (
            patch.dict(
                os.environ,
                {
                    'KVMD_USER': 'admin',
                    'KVMD_PASS': 'password',
                    'KVMD_SECRET': 'JBSWY3DPEHPK3PXP',
                },
                clear=True,
            ),
            patch('hoststate.get_json') as get_json,
        ):
            self.assertIsNone(hoststate.kvmd_power())

        get_json.assert_not_called()

    def test_rejects_malformed_totp_secret(self):
        with (
            patch.dict(
                os.environ,
                {
                    'KVMD_USER': 'admin',
                    'KVMD_PASS': 'password',
                    'KVMD_SECRET': 'not-valid-base32!',
                },
                clear=True,
            ),
            patch('hoststate.get_json') as get_json,
        ):
            self.assertIsNone(hoststate.kvmd_power())

        get_json.assert_not_called()

    def test_returns_none_for_invalid_power_response(self):
        response = {'result': {'leds': {'power': 'on'}}}
        with (
            patch.dict(
                os.environ,
                {
                    'KVMD_USER': 'admin',
                    'KVMD_PASS': 'password',
                    'KVMD_SECRET': 'configured-secret',
                },
                clear=True,
            ),
            patch('hoststate.pyotp.TOTP') as totp,
            patch('hoststate.get_json', return_value=response),
        ):
            totp.return_value.now.return_value = '123456'

            self.assertIsNone(hoststate.kvmd_power())

    def test_returns_none_when_ca_bundle_cannot_be_loaded(self):
        with (
            patch.dict(
                os.environ,
                {
                    'KVMD_USER': 'admin',
                    'KVMD_PASS': 'password',
                    'KVMD_SECRET': 'configured-secret',
                    'KVMD_CA_CERT': '/missing/kvmd-ca.pem',
                },
                clear=True,
            ),
            patch('hoststate.pyotp.TOTP') as totp,
            patch(
                'hoststate.get_json',
                side_effect=OSError('CA bundle not found'),
            ),
        ):
            totp.return_value.now.return_value = '123456'

            self.assertIsNone(hoststate.kvmd_power())


if __name__ == '__main__':
    unittest.main()
