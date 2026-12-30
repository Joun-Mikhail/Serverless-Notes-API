# AWS cost analysis (version 1.3)

Every figure on this page is the output of `scripts/costs/cost_model.py`, stored in
`evidence/aws/cost-model.json`. The unit prices are list prices for `eu-north-1`, read from the AWS
Price List API on 29 December 2026 (`evidence/aws/prices-2026-12-29.json`). Prices exclude VAT and
can change.

```
python scripts/costs/cost_model.py evidence/aws/prices-2026-12-29.json \
    evidence/campaign-e-2026-12-29/load.json evidence/aws/cost-model.json
```

## Assumptions

- Mix: 50 % list, 25 % read, 10 % create, 10 % update, 5 % delete.
- Lambda: 256 MB, 30 ms billed per call. A note has about 1 KB, a list returns 20 notes
  (about 25 KB, measured in campaign E).
- 1 GB is 10^9 bytes. Logs are kept for 14 days. 14 alarm metrics and 1 custom metric.
- No free allowance is used, except the first 10,000 Cognito users. Data transfer is counted in full
  at USD 0.09 per GB, although AWS gives 100 GB per month for free.

## Scenarios (USD per month)

| | Demonstration | Small | Moderate |
|---|---:|---:|---:|
| Users per month | 5 | 200 | 5,000 |
| Requests per month | 10,000 | 300,000 | 5,000,000 |
| API Gateway | 0.03 | 1.05 | 17.50 |
| Lambda requests | < 0.01 | 0.06 | 1.00 |
| Lambda duration | < 0.01 | 0.03 | 0.50 |
| DynamoDB writes | 0.01 | 0.20 | 3.35 |
| DynamoDB reads | < 0.01 | 0.08 | 1.34 |
| DynamoDB storage | < 0.01 | 0.01 | 0.27 |
| CloudWatch logs | 0.01 | 0.18 | 3.01 |
| Data transfer | 0.01 | 0.35 | 5.79 |
| Alarms and custom metric | 1.70 | 1.70 | 1.70 |
| Cognito | 0 | 0 | 0 |
| **Total (USD)** | **1.77** | **3.66** | **34.46** |

Without traffic the system costs USD 1.70 per month, almost all for the alarms.
Without the free Cognito users the moderate scenario would cost USD 27.50 more.

## Comparison with a server

A server price includes a 20 GB disk and a public address. The database and data transfer are added
for both sides. A load balancer, a second instance and maintenance are not included.

| Server | USD per month | Break-even, million requests |
|---|---:|---:|
| t4g.nano | 8.46 | 1.5 |
| t4g.small | 17.88 | 3.7 |
| t3.small | 21.09 | 4.4 |
| t4g.medium | 30.43 | 6.5 |
| m7g.large | 68.61 | 15.2 |

At a steady 100 requests per second (about 263 million per month) the serverless backend costs about
USD 1,710, and a t4g.small server with the database about USD 580. Data
transfer adds about USD 304 to both.

## Cost risk

- A client with a valid token can keep up about 50 requests per second across the five note methods:
  about USD 856 per month. The throttle works on a best-effort basis.
- A list of 100 long notes can return up to 1 MB: about USD 111 per million requests.
- Rejected requests are written to the access log. A flood at 10,000 requests per second would cost
  about USD 2,682 per month in logs.
- A budget only notifies. It does not stop resources.

## Comparison with the bill

Cost Explorer, `evidence/aws/cost-explorer-2026-12-29.json`: USD 0.55 on 26 December and USD 8.91 on
27 and 28 December, paid by Free-plan credits. The estimates for those tests were USD 0.64 and 10.40.
Requests rejected with 429 were not billed in this account (`evidence/aws/billed-requests-2026-12-29.json`).
The bill for 29 December was not queried.
