# Costs

The full cost analysis — unit prices, assumptions, three usage scenarios (very low / small / moderate), free-tier caveats and cost controls — is in [`AWS_COST_ANALYSIS.md`](../AWS_COST_ANALYSIS.md) at the repository root.

Frontend hosting (S3 + CloudFront, added 2026-11-17): about $0 per month at thesis scale — CloudFront's always-free tier covers 1 TB and 10 million requests a month, and the site is about 0.5 MB in S3 (unit prices in `AWS_COST_ANALYSIS.md`). Pay-as-you-go, no flat-rate plan, no WAF, no domain.

Summary for version 1.3, at list price: USD 1.70 per month without traffic, USD 1.77 for demonstration use, USD 3.66 for 300,000 requests and USD 34.46 for 5 million requests with 5,000 users. All figures come from `scripts/costs/cost_model.py` and are stored in `evidence/aws/cost-model.json`.
