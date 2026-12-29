"""The cost model, checked against values worked out by hand (no AWS)."""

import pytest
from cost_model import break_even, dynamo_units, serverless

PRICES = {name: {"usd": usd} for name, usd in {
    "restRequest": 3.5e-6, "lambdaRequest": 2e-7, "lambdaGbSecond": 1e-5, "dynamoWrite": 1e-6,
    "dynamoRead": 1e-7, "dynamoStorage": 0.25, "logIngestion": 0.5, "logStorage": 0.03,
    "alarmMetric": 0.1, "customMetric": 0.3, "transferOut": 0.09}.items()}
BYTES = {"list": 20000, "get": 1000, "create": 1000, "update": 1000, "delete": 0}


def test_units_of_the_standard_mix() -> None:
    # 25 % writes x (2 units table + 2 units index); 25 % reads of 1 unit, 50 % lists of 3.5
    assert dynamo_units() == pytest.approx((1.0, 2.0))


def test_one_million_requests() -> None:
    parts = serverless(PRICES, requests=1_000_000, users=20_000, stored_gb=2, bytes_of=BYTES)
    assert parts["API Gateway"] == pytest.approx(3.5)
    assert parts["Lambda requests"] == pytest.approx(0.2)
    assert parts["Lambda duration"] == pytest.approx(1_000_000 * 0.030 * 0.25 * 1e-5)
    assert parts["DynamoDB writes"] == pytest.approx(1.0)
    assert parts["DynamoDB reads"] == pytest.approx(0.2)
    assert parts["DynamoDB storage"] == pytest.approx(0.5)
    assert parts["Data transfer"] == pytest.approx((0.5 * 20000 + 0.45 * 1000) * 1e6 / 1e9 * 0.09)
    assert parts["Alarms and custom metric"] == pytest.approx(14 * 0.1 + 0.3)
    assert parts["Cognito"] == pytest.approx(10_000 * 0.0055)  # above the free 10,000
    assert serverless(PRICES, requests=1, users=10_000, stored_gb=0, bytes_of=BYTES)["Cognito"] == 0
    assert parts["CloudWatch logs"] == pytest.approx((900 + 189) * 1e6 / 1e9 * (0.5 + 0.03 * 14 / 30))


def test_break_even() -> None:
    assert break_even(server_fixed=18, fixed=2, per_million=6, server_per_million=2) == pytest.approx(4)
