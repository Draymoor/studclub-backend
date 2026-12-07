import pytest

from .conftest import Server, login


async def test_body_over_limit_rejected(server, monkeypatch):
    monkeypatch.setattr('server.app.main.MAX_BODY_BYTES', 16)
    response = await server.post('/api/login',
                                 json={'login': 'admin', 'password': 'anna123', 'extra': 'x' * 64})
    assert response.status_code == 413


async def test_malformed_json_rejected(server):
    for body in [b'{', b'{"a":', b'\xff\xfe']:
        response = await server.client.post('/api/login', content=body,
                                            headers={'content-type': 'application/json'})
        assert response.status_code == 400, body
        assert response.json() == {'message': 'Некорректный JSON в теле запроса'}


async def test_empty_body_passes_validation_to_handler(server):
    response = await server.client.post('/api/login', content=b'',
                                        headers={'content-type': 'application/json'})
    assert response.status_code == 400
    assert response.json() == {'message': 'Body must be an object'}


async def test_api_version_on_patch_and_delete(server):
    cookies = await login(server, 'admin')
    patch = await server.patch('/api/rooms/missing', cookies=cookies, json={'name': 'X'},
                               headers={'X-API-Version': '2.0'})
    assert patch.status_code == 400
    delete = await server.delete('/api/rooms/missing', cookies=cookies,
                                 headers={'X-API-Version': '2.0'})
    assert delete.status_code == 400