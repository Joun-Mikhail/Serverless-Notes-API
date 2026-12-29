"""Static checks of infrastructure/template.yaml: authorization and error envelopes at the edge.

These complement cfn-lint and `sam validate`, which check that the template is valid but not
that it keeps this project's security rules.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest
import yaml

TEMPLATE = Path(__file__).resolve().parents[3] / "infrastructure" / "template.yaml"

ROUTES = {
    "CreateNoteFunction": ("POST", "/notes", "notes/write", "dynamodb:PutItem"),
    "ListNotesFunction": ("GET", "/notes", "notes/read", "dynamodb:Query"),
    "GetNoteFunction": ("GET", "/notes/{id}", "notes/read", "dynamodb:GetItem"),
    "UpdateNoteFunction": ("PUT", "/notes/{id}", "notes/write", "dynamodb:UpdateItem"),
    "DeleteNoteFunction": ("DELETE", "/notes/{id}", "notes/write", "dynamodb:DeleteItem"),
}


class _CfnLoader(yaml.SafeLoader):
    """SafeLoader that accepts CloudFormation short-form tags (!Ref, !Sub, ...)."""


def _tag(loader: yaml.SafeLoader, tag_suffix: str, node: yaml.Node) -> Any:
    if isinstance(node, yaml.ScalarNode):
        value: Any = loader.construct_scalar(node)
    elif isinstance(node, yaml.SequenceNode):
        value = loader.construct_sequence(node)
    else:
        value = loader.construct_mapping(node)  # type: ignore[arg-type]
    return {f"!{tag_suffix}": value}


_CfnLoader.add_multi_constructor("!", _tag)


@pytest.fixture(scope="module")
def resources() -> dict[str, Any]:
    template = yaml.load(TEMPLATE.read_text(encoding="utf-8"), Loader=_CfnLoader)  # noqa: S506
    return dict(template["Resources"])


@pytest.mark.parametrize("function", sorted(ROUTES))
def test_every_route_names_the_authorizer_and_one_scope(
    resources: dict[str, Any], function: str
) -> None:
    """SAM rejects AuthorizationScopes without an explicit Authorizer (first deployment)."""
    method, path, scope, _ = ROUTES[function]
    event = resources[function]["Properties"]["Events"]["Api"]["Properties"]
    assert (event["Method"], event["Path"]) == (method, path)
    assert event["Auth"]["Authorizer"] == "CognitoAuthorizer"
    assert event["Auth"]["AuthorizationScopes"] == [scope]


@pytest.mark.parametrize("function", sorted(ROUTES))
def test_each_function_has_exactly_one_dynamodb_action(
    resources: dict[str, Any], function: str
) -> None:
    statements = [
        statement
        for policy in resources[function]["Properties"]["Policies"]
        for statement in policy["Statement"]
    ]
    assert [s["Action"] for s in statements] == [ROUTES[function][3]]
    assert all("*" not in str(s["Resource"]) for s in statements)


@pytest.mark.parametrize(
    ("response_type", "status", "code"),
    [
        ("UNAUTHORIZED", 401, "UNAUTHORIZED"),
        ("ACCESS_DENIED", 403, "FORBIDDEN"),
        ("MISSING_AUTHENTICATION_TOKEN", 404, "NOT_FOUND"),
        ("THROTTLED", 429, "THROTTLED"),
        ("REQUEST_TOO_LARGE", 413, "PAYLOAD_TOO_LARGE"),
    ],
)
def test_gateway_errors_use_the_api_envelope(
    resources: dict[str, Any], response_type: str, status: int, code: str
) -> None:
    """Errors raised by API Gateway itself look like the Lambda errors and carry CORS."""
    response = resources["NotesApi"]["Properties"]["GatewayResponses"][response_type]
    assert response["StatusCode"] == status
    assert f'"code":"{code}"' in response["ResponseTemplates"]["application/json"]
    assert "Access-Control-Allow-Origin" in response["ResponseParameters"]["Headers"]


def test_api_redeploys_on_every_update(resources: dict[str, Any]) -> None:
    """Parameter-only changes (AllowedOrigin) must reach the live stage (ADR 0009)."""
    assert resources["NotesApi"]["Properties"]["AlwaysDeploy"] is True


def test_dynamodb_alarm_covers_the_table_and_its_index(resources: dict[str, Any]) -> None:
    metrics = resources["DynamoThrottleAlarm"]["Properties"]["Metrics"]
    watched = {
        (
            m["MetricStat"]["Metric"]["MetricName"],
            tuple(sorted(d["Name"] for d in m["MetricStat"]["Metric"]["Dimensions"])),
        )
        for m in metrics
        if "MetricStat" in m
    }
    assert watched == {
        (name, dimensions)
        for name in ("ReadThrottleEvents", "WriteThrottleEvents")
        for dimensions in (("TableName",), ("GlobalSecondaryIndexName", "TableName"))
    }


def test_delete_account_has_only_the_three_actions_it_needs(resources: dict[str, Any]) -> None:
    properties = resources["DeleteAccountFunction"]["Properties"]
    statements = [s for p in properties["Policies"] for s in p["Statement"]]
    assert [s["Action"] for s in statements] == [
        "dynamodb:Query",
        "dynamodb:DeleteItem",
        "cognito-idp:AdminDeleteUser",
    ]
    assert [s["Resource"] for s in statements] == [
        {"!Sub": "${NotesTable.Arn}/index/byUser"},
        {"!GetAtt": "NotesTable.Arn"},
        {"!GetAtt": "UserPool.Arn"},
    ]
    event = properties["Events"]["Api"]["Properties"]
    assert (event["Method"], event["Path"]) == ("DELETE", "/account")
    assert event["Auth"] == {
        "Authorizer": "CognitoAuthorizer",
        "AuthorizationScopes": ["notes/write"],
    }


def test_access_log_has_no_address_token_or_content(resources: dict[str, Any]) -> None:
    setting = resources["NotesApi"]["Properties"]["AccessLogSetting"]["!If"][1]
    log_format = setting["Format"]
    fields = set(re.findall(r"\$context\.([A-Za-z0-9_.]+)", log_format))
    assert fields == {
        "requestId",
        "requestTime",
        "httpMethod",
        "resourcePath",
        "status",
        "error.responseType",
        "authorizer.claims.sub",
    }
    assert resources["ApiAccessLogGroup"]["Properties"]["RetentionInDays"] == {
        "!Ref": "LogRetentionDays"
    }


def test_rejected_requests_are_counted_and_alarmed(resources: dict[str, Any]) -> None:
    metric = resources["RejectedRequestsMetricFilter"]["Properties"]
    assert metric["FilterPattern"] == "{ $.status = 429 }"
    name = metric["MetricTransformations"][0]["MetricName"]
    alarm = resources["RejectedRequestsAlarm"]["Properties"]
    assert alarm["MetricName"] == name
    assert alarm["Namespace"] == metric["MetricTransformations"][0]["MetricNamespace"]
    assert alarm["TreatMissingData"] == "notBreaching"


def test_401_from_the_gateway_names_the_bearer_scheme(resources: dict[str, Any]) -> None:
    """RFC 9110, 15.5.2: a 401 response must carry WWW-Authenticate."""
    responses = resources["NotesApi"]["Properties"]["GatewayResponses"]
    headers = responses["UNAUTHORIZED"]["ResponseParameters"]["Headers"]
    assert headers["WWW-Authenticate"] == "'Bearer'"


def test_admin_function_may_only_enable_and_disable_users(resources: dict[str, Any]) -> None:
    properties = resources["SetUserStatusFunction"]["Properties"]
    statements = [s for p in properties["Policies"] for s in p["Statement"]]
    assert [s["Action"] for s in statements] == [
        ["cognito-idp:AdminEnableUser", "cognito-idp:AdminDisableUser"]
    ]
    assert [s["Resource"] for s in statements] == [{"!GetAtt": "UserPool.Arn"}]
    event = properties["Events"]["Api"]["Properties"]
    assert (event["Method"], event["Path"]) == ("PUT", "/admin/users/{id}")
    assert event["Auth"] == {
        "Authorizer": "CognitoAuthorizer",
        "AuthorizationScopes": ["notes/write"],
    }


def test_admin_group_and_log_group_exist_and_errors_are_alarmed(
    resources: dict[str, Any],
) -> None:
    assert resources["AdminGroup"]["Properties"]["GroupName"] == "admin"
    assert resources["SetUserStatusLogGroup"]["Properties"]["RetentionInDays"] == {
        "!Ref": "LogRetentionDays"
    }
    watched = [
        m["MetricStat"]["Metric"]["Dimensions"][0]["Value"]
        for m in resources["LambdaErrorsAlarm"]["Properties"]["Metrics"]
        if "MetricStat" in m
    ]
    functions = [k for k, v in resources.items() if v["Type"] == "AWS::Serverless::Function"]
    assert watched == [{"!Ref": name} for name in functions]
    alarm = resources["LambdaErrorsAlarm"]["Properties"]
    assert "was throttled" not in alarm["AlarmDescription"]
    assert "five" not in str(alarm["Metrics"][0]["Label"])
