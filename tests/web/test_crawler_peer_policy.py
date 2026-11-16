import pytest
from deploy.sidecars.crawl4ai_runtime.peer import verify_peer, reject_upstream_proxy

class Writer:
    def __init__(self, address): self.address, self.closed = address, False
    def get_extra_info(self, name): return self.address
    def close(self): self.closed = True

@pytest.mark.parametrize('peer, expected', [('8.8.8.8','8.8.8.8'),('::ffff:8.8.8.8','8.8.8.8'),('2001:4860:4860::8888','2001:4860:4860::8888')])
def test_exact_public_peer_matches_pinned_address(peer, expected):
    writer = Writer((peer, 443))
    verify_peer(writer, expected)
    assert not writer.closed

@pytest.mark.parametrize('peer, expected', [('127.0.0.1','8.8.8.8'),('8.8.4.4','8.8.8.8'),(None,'8.8.8.8'),('127.0.0.1','127.0.0.1')])
def test_mismatch_or_missing_or_nonpublic_peer_closes_socket(peer, expected):
    writer = Writer(None if peer is None else (peer,443))
    with pytest.raises(ConnectionError): verify_peer(writer, expected)
    assert writer.closed

@pytest.mark.parametrize('name', ['CRAWL4AI_UPSTREAM_PROXY','HTTP_PROXY','http_proxy','HTTPS_PROXY','https_proxy','ALL_PROXY','all_proxy'])
def test_upstream_proxy_cannot_be_mistaken_for_verified_origin(name):
    with pytest.raises(RuntimeError): reject_upstream_proxy({name:'http://proxy.example:1234'})
    reject_upstream_proxy({})
