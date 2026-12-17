"""Online Supabase identity verification. Local bindings remain the authority for permissions."""
import os
import re
from uuid import UUID

import httpx


def project_url(value):
    value = value.rstrip('/')
    if not re.fullmatch(r'https://[a-z0-9-]+\.supabase\.co', value):
        raise ValueError('Portal Auth requires a hosted Supabase project URL')
    return value


def is_access_token(value):
    return len(value) <= 8192 and re.fullmatch(r'[A-Za-z0-9_-]+(\.[A-Za-z0-9_-]+){2}', value)


class PortalAuth:
    def __init__(self, project, key):
        self.project = project_url(project)
        self.headers = {'apikey': key}
        self.client = httpx.AsyncClient(timeout=7, follow_redirects=False, trust_env=False)

    async def user_id(self, token):
        if not is_access_token(token):
            return None
        try:
            response = await self.client.get(self.project + '/auth/v1/user',
                                             headers={**self.headers, 'Authorization': 'Bearer ' + token})
            if response.status_code == 200:
                user = response.json()
                if user.get('role') == 'authenticated' and not user.get('is_anonymous'):
                    return str(UUID(user['id']))
        except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError):
            return None
        return None

    async def sign_in(self, email, password):
        try:
            response = await self.client.post(self.project + '/auth/v1/token',
                                              params={'grant_type': 'password'}, headers=self.headers,
                                              json={'email': email, 'password': password})
            if response.status_code == 200:
                token = response.json().get('access_token')
                if isinstance(token, str) and is_access_token(token):
                    return token
        except (httpx.HTTPError, ValueError, AttributeError):
            return None
        return None


def configured_portal_auth(mode):
    if mode != 'online' or os.getenv('TRUGVOX_SUPABASE_PORTAL_AUTH') != '1':
        return None
    url = os.getenv('SUPABASE_URL')
    key = os.getenv('SUPABASE_ANON_KEY')
    if url and key:
        return PortalAuth(url, key)
    return None
