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

## Figures and removal of the stack

```bash
uv run --no-project --with matplotlib python scripts/docs/thesis_figures.py   # thesis figures
uv run --no-project --with matplotlib python scripts/docs/make_figures.py     # earlier charts
node scripts/docs/render_diagrams.mjs                                          # earlier diagrams
make destroy                # deletes the backend stack after confirmation
```

The test scripts create temporary users and delete them afterwards. The sequential benchmark uses
the user whose token it is given and deletes the notes that it creates. Several scripts write their
report into `evidence/` by default, so `--output` should name another file if the stored evidence is
to be kept.
