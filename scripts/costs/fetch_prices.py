#!/usr/bin/env python3
"""Read the unit prices used by cost_model.py from the AWS Price List API and store them.

    python scripts/costs/fetch_prices.py evidence/aws/prices-2026-12-29.json

The Price List API is free of charge. All prices are list prices for eu-north-1, first tier.
"""

from __future__ import annotations

import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import boto3

REGION = "eu-north-1"
pricing = boto3.client("pricing", region_name="us-east-1")


def products(code: str, **filters: str) -> list[dict[str, Any]]:
    pages = pricing.get_paginator("get_products").paginate(
        ServiceCode=code,
        Filters=[{"Type": "TERM_MATCH", "Field": k, "Value": v} for k, v in filters.items()])
    return [json.loads(item) for page in pages for item in page["PriceList"]]


def price(code: str, usage_type: str, begin: str = "0", **filters: str) -> dict[str, Any]:
    """The price of one usage type, for the tier that starts at `begin` units."""
    found = []
    for product in products(code, **filters):
        attributes = product["product"]["attributes"]
        if attributes.get("usagetype") != usage_type:
            continue
        for term in product["terms"]["OnDemand"].values():
            for dimension in term["priceDimensions"].values():
                if dimension.get("beginRange", "0") == begin:
                    found.append({"usd": float(dimension["pricePerUnit"]["USD"]),
                                  "unit": dimension["unit"], "usageType": usage_type,
                                  "description": dimension["description"]})
    if len(found) != 1:
        raise LookupError(f"{code} {usage_type} {begin}: {len(found)} prices {found}")
    return found[0]


def instance(kind: str) -> dict[str, Any]:
    return price("AmazonEC2", f"EUN1-BoxUsage:{kind}", regionCode=REGION, instanceType=kind,
                 operatingSystem="Linux", tenancy="Shared", preInstalledSw="NA",
                 capacitystatus="Used", operation="RunInstances")


def main() -> None:
    api = {"regionCode": REGION}
    prices = {
        "restRequest": price("AmazonApiGateway", "EUN1-ApiGatewayRequest", **api),
        "httpRequest": price("AmazonApiGateway", "EUN1-ApiGatewayHttpRequest", **api),
        "lambdaRequest": price("AWSLambda", "EUN1-Request-ARM", **api),
        "lambdaGbSecond": price("AWSLambda", "EUN1-Lambda-GB-Second-ARM", **api),
        "dynamoWrite": price("AmazonDynamoDB", "EUN1-WriteRequestUnits", **api),
        "dynamoRead": price("AmazonDynamoDB", "EUN1-ReadRequestUnits", **api),
        # the first 25 GB of storage are free; this is the price above them
        "dynamoStorage": price("AmazonDynamoDB", "EUN1-TimedStorage-ByteHrs", begin="25", **api),
        "logIngestion": price("AmazonCloudWatch", "EUN1-DataProcessing-Bytes", **api),
        "logStorage": price("AmazonCloudWatch", "EUN1-TimedStorage-ByteHrs", **api),
        "alarmMetric": price("AmazonCloudWatch", "EUN1-CW:AlarmMonitorUsage", **api),
        "customMetric": price("AmazonCloudWatch", "EUN1-CW:MetricMonitorUsage", **api),
        "transferOut": price("AWSDataTransfer", "EUN1-DataTransfer-Out-Bytes",
                             fromRegionCode=REGION, toLocation="External"),
        "gp3Storage": price("AmazonEC2", "EUN1-EBS:VolumeUsage.gp3", regionCode=REGION,
                            volumeApiName="gp3"),
        "publicIpv4": price("AmazonVPC", "EUN1-PublicIPv4:InUseAddress", **api),
        **{kind: instance(kind)
           for kind in ("t4g.nano", "t4g.small", "t3.small", "t4g.medium", "m7g.large")},
    }
    Path(sys.argv[1]).write_text(json.dumps(
        {"fetchedAt": datetime.now(UTC).isoformat(timespec="seconds"), "region": REGION,
         "source": "AWS Price List API (pricing:GetProducts), list prices",
         "prices": prices}, indent=2) + "\n")
    for name, value in prices.items():
        print(f"{name:14} {value['usd']:<14} {value['unit']:10} {value['description'][:70]}")


if __name__ == "__main__":
    main()
