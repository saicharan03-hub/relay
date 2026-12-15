import pytest

from app.engine import backoff_delay
from app.handlers import assert_public_url
from app.metrics import percentile
from app.ratelimit import RateLimiter


def test_backoff_is_bounded_and_jittered():
    assert backoff_delay(1, 1, 30, rng=lambda: 1.0) == 1
    assert backoff_delay(4, 1, 30, rng=lambda: 1.0) == 8
    assert backoff_delay(10, 1, 30, rng=lambda: 1.0) == 30          # capped
    assert backoff_delay(3, 1, 30, rng=lambda: 0.0) == 0            # full jitter can be zero


def test_percentile():
    assert percentile([], .5) is None
    assert percentile([5], .95) == 5
    assert percentile([1, 2, 3, 4], .5) == 2.5
    assert percentile(list(range(101)), .95) == 95


def test_token_bucket_refills():
    t = [0.0]
    rl = RateLimiter(2, 1.0, clock=lambda: t[0])
    assert rl.take("u")[0] and rl.take("u")[0]
    ok, wait = rl.take("u")
    assert not ok and wait == pytest.approx(1.0)
    t[0] += 1.0
    assert rl.take("u")[0]
    assert rl.take("other")[0]                                     # buckets are per key


@pytest.mark.parametrize("url", ["http://127.0.0.1/", "http://localhost:8000", "http://169.254.169.254/latest/meta-data",
                                 "http://10.0.0.5/", "http://[::1]/"])
def test_ssrf_guard_blocks_private_targets(url):
    with pytest.raises(ValueError):
        assert_public_url(url)
