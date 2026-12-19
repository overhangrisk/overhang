from overhang.http import HttpError
from overhang.sources.evm import Evm


class FakeHttp:
    def __init__(self):
        self.posts = []

    def get(self, url, **kw):
        return {"status": "0", "message": "NOTOK",
                "result": "Free API access is not supported for this chain. Please upgrade your api plan"}

    def post(self, url, json_body, **kw):
        self.posts.append(url)
        return {"jsonrpc": "2.0", "id": 1, "result": hex(9_305_844 * 10**18)}


def test_bsc_balance_falls_back_to_public_rpc():
    http = FakeHttp()
    evm = Evm(http, key="k")
    assert evm.balance("bsc", "0xabc", "0x6f1f0a1ccc76d2d292249b19c19e401f0e843ba9", 18) == 9_305_844
    assert http.posts == ["https://bsc-rpc.publicnode.com"]


def test_bsc_transfers_unavailable_returns_none():
    assert Evm(FakeHttp(), key="k").transfers("bsc", "0xabc", "0xdef", 18) is None


def test_ethereum_error_is_not_swallowed():
    try:
        Evm(FakeHttp(), key="k").balance("ethereum", "0xabc", "0xdef", 18)
        assert False
    except HttpError:
        pass
