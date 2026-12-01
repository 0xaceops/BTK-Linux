"""Public HTTPS fetching with bounded, validated redirects and TLS verification."""
from urllib.parse import urljoin, urlparse
import requests

HEADERS = {'User-Agent': 'Mozilla/5.0 (compatible; A6CareerHub/2.0)'}


class SourceFetchError(ValueError):
    pass


class SourceAccessRequired(SourceFetchError):
    """The public response is an access wall, not a usable job document."""
    pass


def fetch_public(url, session=None):
    from .crawlers import safe_public_url
    client = session or requests
    visited = set()
    for _ in range(6):
        if url in visited:
            raise SourceFetchError('Vòng lặp chuyển hướng')
        visited.add(url)
        if not safe_public_url(url):
            raise SourceFetchError('URL chuyển hướng không phải HTTPS công khai hợp lệ')
        response = client.get(url, headers=HEADERS, timeout=(8, 20), allow_redirects=False)
        if response.status_code in (301, 302, 303, 307, 308):
            location = response.headers.get('Location')
            if not location:
                raise SourceFetchError(f'HTTP {response.status_code}: thiếu Location')
            url = urljoin(url, location)
            continue
        if response.status_code in (401, 403):
            raise SourceAccessRequired(f'HTTP {response.status_code}: nguồn yêu cầu quyền truy cập hoặc chặn worker tại {url}')
        if response.status_code != 200:
            raise SourceFetchError(f'HTTP {response.status_code} tại {url}')
        if len(response.content) > 8_000_000:
            raise SourceFetchError('Nội dung vượt giới hạn 8 MB')
        return response
    raise SourceFetchError('Quá 5 lần chuyển hướng')


def explain_error(exc):
    if isinstance(exc, requests.exceptions.SSLError):
        if 'UNEXPECTED_EOF' in str(exc):
            return 'Máy chủ/ngõ mạng ngắt bắt tay TLS (UNEXPECTED_EOF); ' + str(exc)[:350]
        return 'Không xác minh được kết nối TLS; ' + str(exc)[:350]
    if isinstance(exc, requests.exceptions.Timeout):
        return 'Nguồn phản hồi quá thời gian chờ'
    if isinstance(exc, requests.exceptions.ConnectionError):
        return 'Không kết nối được tới nguồn: ' + str(exc)[:250]
    return str(exc)[:500]
