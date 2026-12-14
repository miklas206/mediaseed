import httpx
import pytest
from fastapi.testclient import TestClient
from mediaseed.app import create_app
from mediaseed.safari_setup import validate_origin

@pytest.mark.parametrize('value',['https://evil.example','https://testserver:99','https://user@testserver','https://testserver/?secret=1','https://testserver/#a','https://testserver/\n// @match *://*/*','javascript:alert(1)'])
def test_reject_other_origins(value):
    with pytest.raises(ValueError):validate_origin(value,'testserver','http')

def test_installer_and_existing_auth(tmp_path):
    with TestClient(create_app(tmp_path,'http://testserver',qbit_password='synthetic',transport=httpx.MockTransport(lambda r:httpx.Response(200,text='Ok.')))) as c:
        r=c.get('/browser/mediaseed.user.js?origin=https://testserver')
        assert r.status_code==200
        assert r.headers['cache-control']=='no-store'
        assert '// @match https://testserver/*' in r.text
        assert 'startMediaSeedUserscript("https://testserver")' in r.text
        assert 'async function mediaSeedBridge' in r.text
        assert '// @grant GM.openInTab' in r.text
        assert 'GM.xmlHttpRequest' not in r.text
        assert c.get('/api/auth/me').status_code==401
        assert c.get('/browser/mediaseed.user.js?origin=https://evil.example').status_code==400
        assert c.get('/browser/mediaseed.user.js?origin=http://testserver&origin=https://testserver').status_code==400
        assert c.get('/static/safari-userscript.js').status_code==200
        assert 'Userscripts' in c.get('/static/extensions.html').text

def test_proxy_port_retained():
    assert validate_origin('https://seed.example:18800','seed.example:18800','http')=='https://seed.example:18800'
