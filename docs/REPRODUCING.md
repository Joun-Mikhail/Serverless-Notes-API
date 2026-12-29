# Reproducing the evaluation

Run the commands from the root of the repository. The deployment needs valid AWS credentials, and
the measurement scripts use the stack `serverless-notes-dev` in `eu-north-1` unless
`--stack-name` and `--region` say otherwise. A profile created with `aws login` needs its
short-lived credentials exported first.

## Setup, local tests and deployment

```bash
eval "$(aws configure export-credentials --profile <profile> --format env)"
make setup                  # install backend and frontend dependencies
make check                  # lint, type check, tests, build
make validate               # cfn-lint and sam validate
make deploy                 # backend stack, change set confirmed by hand
make deploy-hosting         # S3 and CloudFront stack
make publish-frontend       # build and upload the web client
```

## Measurements on the deployed stack

```bash
# functional, security, CORS and throttling checks
python scripts/testing/live_api_tests.py --stack-name serverless-notes-dev
# invalid tokens; waits about one hour unless --skip-expiry is given
python scripts/testing/token_security_tests.py --stack-name serverless-notes-dev

# sequential benchmark; needs the access token of a signed-in user
NOTES_ACCESS_TOKEN=<access token> python scripts/testing/benchmark.py \
    --base-url <ApiBaseUrl stack output> --cycles 100 --pause-ms 100 \
    --label aws-dev --output sequential.json

# concurrency benchmark with the default levels
python scripts/testing/concurrency_benchmark.py --output concurrency.json
# throttle run, mixed workload
python scripts/testing/concurrency_benchmark.py --levels 8 --per-level 100 \
    --paced-clients 4 --paced-rps 20 --paced-requests 100 --output throttle.json
# throttle run, one method only
python scripts/testing/concurrency_benchmark.py --only-get --levels 8 --per-level 100 \
    --paced-clients 4 --paced-rps 20 --paced-requests 100 --output throttle-single-method.json

# read-only; makes two Cost Explorer calls
python scripts/testing/collect_aws_evidence.py --start <ISO time> --end <ISO time>
```

## Follow-up tests of 26 December 2026

```bash
aws login   # boto3 with botocore[crt] refreshes the session
python scripts/testing/followup_evaluation.py env versions conflict
python scripts/testing/followup_evaluation.py signout hmac latency
python scripts/testing/followup_evaluation.py memory throttle load
python scripts/testing/followup_evaluation.py metrics prices revoke
```

The settings of each test, such as the numbers of requests, memory sizes, client counts and
durations, are constants in this script. Latency was measured with `curl --http1.1` and the `-w`
variables `time_namelookup`, `time_connect`, `time_appconnect`, `time_starttransfer` and
`time_total`.

## Version 1.1: load test in the region and server comparison (27 December 2026)

```bash
git checkout v1.1-eval   # the deployed code of this campaign
# later commits on main add the comparison scripts and the results
git checkout main
python scripts/comparison/aws_setup.py up       # temporary table, role, security group, two instances
python scripts/comparison/aws_setup.py status   # until "done"
python scripts/comparison/aws_setup.py fetch    # results into evidence/campaign-c-2026-12-27/
python scripts/comparison/aws_setup.py down     # only after fetch: the table holds the results
python scripts/testing/aws_screenshots.py       # screenshots; removes its test users
```

The load generator runs on an instance of its own and raises the stage throttle for the
serverless runs; it restores it itself, and a timer restores it if the program hangs. The
server variant (`scripts/comparison/server.py`) runs the unchanged handlers under gunicorn
with token verification on a `t4g.small`. Results of the run: `load-comparison.json` and
`load-comparison-requests.csv.gz` (every request), `lambda-metrics.json`, `ec2-metrics.json`.
`incident-faulty-deployment.json` records a failed deployment of the same day.

## Version 1.2 and campaign D

```bash
python scripts/deployment/deploy_checked.py plan                               # package check, change set
python scripts/deployment/deploy_checked.py execute --change-set <name>        # deploy, then smoke test
python scripts/testing/account_deletion_tests.py
python scripts/testing/access_log_check.py
CAMPAIGN=d python scripts/comparison/aws_setup.py up       # temporary table, role, group, two instances
CAMPAIGN=d python scripts/comparison/aws_setup.py status
CAMPAIGN=d python scripts/comparison/aws_setup.py fetch    # into evidence/campaign-d-2026-12-28/
CAMPAIGN=d python scripts/comparison/aws_setup.py down     # delete everything tagged thesis-temp
python scripts/comparison/summarize_d.py                   # recompute every run from the raw requests
```

`ONLY=<run names, comma separated>` before `up` repeats single serverless runs while the temporary
resources still exist.

## Version 1.3, campaign E and the cost model

```bash
python scripts/testing/v13_live_tests.py          # roles, recent sign-in, sign-out (about 15 min)
python scripts/testing/aws_screenshots.py --frontend frontend --version 1.3 --commit <commit>
CAMPAIGN=e python scripts/comparison/aws_setup.py up     # then status, fetch, down
python scripts/comparison/export_lambda_metrics.py evidence/campaign-e-2026-12-29
python scripts/costs/fetch_prices.py
python scripts/costs/billed_requests.py
python scripts/costs/cost_model.py evidence/aws/prices-2026-12-29.json evidence/campaign-e-2026-12-29/load.json evidence/aws/cost-model.json
```

## Figures and removal of the stack

```bash
uv run --no-project --with matplotlib python scripts/docs/thesis_figures.py   # thesis charts (needs pdflatex)
python scripts/docs/thesis_diagrams.py --icons <unpacked AWS icon package>     # thesis diagrams
python scripts/docs/cloudwatch_graphs.py                                       # data points, until 11 January 2027
uv run --no-project --with matplotlib python scripts/docs/make_figures.py     # earlier charts
node scripts/docs/render_diagrams.mjs                                          # earlier diagrams
make destroy                # deletes the backend stack after confirmation
```

The diagrams need `pdflatex`, `rsvg-convert` and the AWS Architecture Icons package from
<https://aws.amazon.com/architecture/icons/>, which is not stored here. CloudWatch keeps
one-minute data points for 15 days; the plotted points are stored in
`evidence/campaign-c-2026-12-27/cloudwatch-graphs.json`.

The test scripts create temporary users and delete them afterwards. The sequential benchmark uses
the user whose token it is given and deletes the notes that it creates. Several scripts write their
report into `evidence/` by default, so `--output` should name another file if the stored evidence is
to be kept.
