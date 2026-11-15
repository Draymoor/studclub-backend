from .conftest import login


async def test_health(server):
    response = await server.get('/api/health')
    assert response.status_code == 200
    assert response.json() == {'status': 'ok'}
