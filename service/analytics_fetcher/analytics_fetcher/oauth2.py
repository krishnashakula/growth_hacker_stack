import os
import json
from datetime import datetime, timedelta
from typing import Dict, Optional, List
import aiohttp
from dataclasses import dataclass
from jose import jwt, JWTError


@dataclass
class OAuth2Config:
    """OAuth2 configuration settings."""
    client_id: str
    client_secret: str
    auth_url: str
    token_url: str
    redirect_uri: str
    scopes: List[str]
    token_expire_minutes: int = 60


class OAuth2Manager:
    """OAuth2 authentication manager."""
    
    def __init__(self, config: OAuth2Config):
        self.config = config
        self.tokens: Dict[str, Dict] = {}
    
    async def get_authorization_url(self, state: str) -> str:
        """Get OAuth2 authorization URL."""
        params = {
            'client_id': self.config.client_id,
            'redirect_uri': self.config.redirect_uri,
            'scope': ' '.join(self.config.scopes),
            'response_type': 'code',
            'state': state
        }
        
        auth_url = f"{self.config.auth_url}?{'&'.join(f'{k}={v}' for k, v in params.items())}"
        return auth_url
    
    async def exchange_code_for_token(self, code: str) -> Dict:
        """Exchange authorization code for access token."""
        async with aiohttp.ClientSession() as session:
            data = {
                'client_id': self.config.client_id,
                'client_secret': self.config.client_secret,
                'grant_type': 'authorization_code',
                'code': code,
                'redirect_uri': self.config.redirect_uri
            }
            
            async with session.post(self.config.token_url, data=data) as response:
                if response.status != 200:
                    raise ValueError("Failed to exchange code for token")
                
                token_data = await response.json()
                self._store_token(token_data)
                return token_data
    
    def _store_token(self, token_data: Dict):
        """Store token data with expiration."""
        user_id = self._extract_user_id(token_data['access_token'])
        self.tokens[user_id] = {
            'access_token': token_data['access_token'],
            'refresh_token': token_data.get('refresh_token'),
            'expires_at': datetime.utcnow() + timedelta(seconds=token_data['expires_in'])
        }
    
    def _extract_user_id(self, token: str) -> str:
        """Extract user ID from JWT token."""
        try:
            payload = jwt.decode(token, self.config.client_secret, algorithms=['HS256'])
            return payload.get('sub')
        except JWTError:
            return token[:8]  # Fallback to token prefix if not JWT
    
    async def refresh_token(self, user_id: str) -> Optional[Dict]:
        """Refresh access token using refresh token."""
        if user_id not in self.tokens or not self.tokens[user_id].get('refresh_token'):
            return None
        
        async with aiohttp.ClientSession() as session:
            data = {
                'client_id': self.config.client_id,
                'client_secret': self.config.client_secret,
                'grant_type': 'refresh_token',
                'refresh_token': self.tokens[user_id]['refresh_token']
            }
            
            async with session.post(self.config.token_url, data=data) as response:
                if response.status != 200:
                    return None
                
                token_data = await response.json()
                self._store_token(token_data)
                return token_data
    
    def get_valid_token(self, user_id: str) -> Optional[str]:
        """Get a valid access token for user."""
        if user_id not in self.tokens:
            return None
        
        token_data = self.tokens[user_id]
        if datetime.utcnow() >= token_data['expires_at']:
            return None
        
        return token_data['access_token']
    
    def revoke_token(self, user_id: str):
        """Revoke user's tokens."""
        if user_id in self.tokens:
            del self.tokens[user_id]
