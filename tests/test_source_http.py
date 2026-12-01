from unittest.mock import Mock, patch
import pytest
import requests
from backend.source_http import fetch_public, SourceFetchError, explain_error


def response(status, location=None):
    return Mock(status_code=status, headers={'Location':location} if location else {}, content=b'job')


def test_valid_redirect_follows_to_http_200_without_disabling_tls():
    with patch('backend.crawlers.safe_public_url', return_value=True), patch('requests.get', side_effect=[response(301, '/careers/'),response(200)]) as get:
        assert fetch_public('https://example.com/careers').status_code == 200
        assert get.call_args_list[1].args[0] == 'https://example.com/careers/'
        assert all(call.kwargs.get('verify', True) is True for call in get.call_args_list)


def test_private_redirect_and_redirect_loop_are_rejected():
    with patch('backend.crawlers.safe_public_url', side_effect=[True,False]), patch('requests.get', return_value=response(302,'https://127.0.0.1/')) as get:
        with pytest.raises(SourceFetchError): fetch_public('https://example.com')
        assert get.call_count == 1
    with patch('backend.crawlers.safe_public_url', return_value=True), patch('requests.get', return_value=response(302,'https://example.com')):
        with pytest.raises(SourceFetchError,match='Vòng lặp'): fetch_public('https://example.com')


def test_tls_handshake_error_is_reported_without_insecure_retry():
    with patch('backend.crawlers.safe_public_url', return_value=True), patch('requests.get', side_effect=requests.exceptions.SSLError('UNEXPECTED_EOF_WHILE_READING')) as get:
        with pytest.raises(requests.exceptions.SSLError): fetch_public('https://www.linkedin.com/jobs')
        assert get.call_count == 1
    assert 'TLS' in explain_error(requests.exceptions.SSLError('EOF'))
