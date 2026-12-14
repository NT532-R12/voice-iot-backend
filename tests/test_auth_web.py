import sqlite3
from fastapi.testclient import TestClient
from app.config import Settings
from app.main import create_app


def test_register_login_and_revocable_session(client):
    registration = {'email': 'User@Example.com', 'username': 'Phat', 'password': 'password123'}
    response = client.post('/api/auth/register', json=registration)
    assert response.status_code == 201
    data = response.json()
    assert data['user']['email'] == 'user@example.com'
    assert 'password_hash' not in data['user']
    token = data['access_token']
    assert client.post('/api/auth/register', json=registration).status_code == 409
    assert client.post('/api/auth/login', json={'email': 'user@example.com', 'password': 'incorrect1'}).status_code == 401
    assert client.post('/api/auth/login', json={'email': 'missing@example.com', 'password': 'incorrect1'}).status_code == 401
    login = client.post('/api/auth/login', json={'email': 'USER@example.com', 'password': 'password123'})
    assert login.status_code == 200
    assert login.json()['user']['id'] == data['user']['id']
    headers = {'Authorization': f'Bearer {token}'}
    assert client.get('/api/auth/me', headers=headers).json()['username'] == 'Phat'
    assert client.post('/api/auth/logout', headers=headers).status_code == 200
    assert client.get('/api/auth/me', headers=headers).status_code == 401
    assert client.get('/api/auth/me').status_code == 401
    with sqlite3.connect(client.app.state.room_service.settings.database_path) as conn:
        stored_hash = conn.execute('SELECT password_hash FROM users').fetchone()[0]
        assert 'password123' not in stored_hash
        assert conn.execute('SELECT COUNT(*) FROM user_sessions WHERE token_hash=?', (token,)).fetchone()[0] == 0


def test_registration_validation_and_static_dashboard(client):
    assert client.post('/api/auth/register', json={'email': 'bad', 'username': 'a', 'password': 'password123'}).status_code == 422
    assert client.post('/api/auth/register', json={'email': 'a@example.com', 'username': ' ', 'password': 'password123'}).status_code == 422
    assert client.post('/api/auth/register', json={'email': 'a@example.com', 'username': 'a', 'password': 'short'}).status_code == 422
    page = client.get('/')
    assert page.status_code == 200
    assert 'Voice IoT' in page.text
    assert client.get('/assets/app.js').status_code == 200


def test_session_survives_backend_restart(tmp_path):
    settings = Settings(mqtt_enabled=False, firebase_enabled=False, stt_backend='mock', cnn_model_path=str(tmp_path / 'missing.pt'), database_path=str(tmp_path / 'users.db'))
    with TestClient(create_app(settings)) as client:
        result = client.post('/api/auth/register', json={'email': 'demo@example.com', 'username': 'Demo', 'password': 'password123'})
        assert result.status_code == 201
        token = result.json()['access_token']
    with TestClient(create_app(settings)) as restarted:
        assert restarted.get('/api/auth/me', headers={'Authorization': f'Bearer {token}'}).status_code == 200
