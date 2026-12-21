# Festive Food Rescue

A local-first hackathon MVP for connecting restaurants, caterers, and event hosts with nearby food-support organizations. The donor shares a food photo and handling details, reviews an AI analysis and conservative safety screen, chooses a suitable organization, and confirms a pickup request. Simulated NGO and volunteer actions move the request through pickup and delivery.

All NGO records and volunteer profiles are fictional demo data. The local app does not contact organizations or arrange real pickups.

## Current implementation

- React and Vite donor workflow with image preview, validation, analysis results, safety screen, NGO choice, and explicit request confirmation.
- FastAPI API with Pydantic request and response validation and interactive OpenAPI docs.
- One dispatcher orchestration layer calling a configurable food-analysis provider, deterministic safety rules, NGO matcher, and pickup-brief generator.
- `MockFoodAnalysisProvider` for local runs; every mock result is labeled simulated. `HuggingFaceFoodAnalysisProvider` sends images to hosted Qwen2.5-VL Inference Providers. `BedrockFoodAnalysisProvider` calls Bedrock Converse when explicitly selected and configured. Provider failures are returned as errors and never silently fall back to mock.
- SQLite (default) or DynamoDB persistence for donations and NGO records; images use a selectable local or private S3 storage adapter.
- S3 uploads store only the object key in each donation. Image reads go through a backend endpoint that issues a five-minute presigned GET URL; no public ACL or permanent S3 URL is used.
- Seeded fictional NGO records, address geocoding through OpenStreetMap Nominatim, Haversine distance ranking, category, capacity, hours and radius filtering.
- Guarded workflow: `OPEN → ACCEPTED → PICKED_UP → DELIVERED`; open requests can instead become `REJECTED` or `EXPIRED`.
- Dashboard statistics and recent activity derived from the selected database provider.

## Architecture

```text
React/Vite
    │ multipart image + donation details
    ▼
FastAPI routes ── Pydantic validation
    │
    ├── Dispatcher
    │     ├── Food analysis provider (mock, Hugging Face Qwen, or Bedrock)
    │     ├── Deterministic safety screening
    │     ├── NGO matching (JSON seed + Haversine)
    │     └── Pickup brief generator
    ├── SQLite or DynamoDB repositories
    └── Image storage adapter (local files or private S3)
```

The provider, image-storage, and repository boundaries keep AWS integration replaceable. S3 image storage and optional DynamoDB persistence are supported; SNS, Lambda, API Gateway, and Amplify are not connected, and nothing is deployed to AWS.

## Technology

- Frontend: React 18, Vite, JavaScript, CSS, Lucide React.
- Backend: Python, FastAPI, Pydantic, Boto3.
- Local persistence: SQLite and either files under `backend/uploads/` or private S3 objects.
- NGO seed: `backend/data/ngos.json`.

## Repository layout

```text
backend/
  data/ngos.json                 Fictional Chennai and Bengaluru demo organizations
  main.py                        FastAPI application, CORS, upload serving
  models/schemas.py              Validated API models
  routes/rescue.py               Analysis, donations, actions, dashboard APIs
  services/
    geocoding.py                 Cached, rate-limited Nominatim lookup
    notifications.py             Optional SNS event publisher
    bedrock_service.py           Bedrock Converse implementation
    huggingface_service.py       Hugging Face hosted Qwen vision model implementation
    database.py                  SQLite connection/schema setup
    dispatcher.py                Workflow orchestration
    donation_repository.py       SQLite persistence adapter and provider selector
    dynamodb_repository.py       DynamoDB donation and NGO adapters
    food_analysis_provider.py    Mock/Bedrock provider interface
    food_safety.py               Deterministic screening
    ngo_matching.py              Capacity/radius/category/hour matching
    pickup_generator.py          Pickup brief and references
    storage.py                   Local and S3 image storage adapters
  tests/test_mvp.py              Backend workflow and rule tests
  requirements.txt
  requirements-dev.txt
frontend/
  src/App.jsx                    Donor flow and operational dashboard
  src/services/api.js            Frontend API client
  src/styles.css                 Existing visual system
  src/workflow.css               Dashboard/workflow styling
```

## Run locally

Requires Python 3.10+ and Node.js 20+.

### Backend

From the repository root in PowerShell:

```powershell
py -m venv backend/.venv
backend/.venv/Scripts/python.exe -m pip install -r backend/requirements-dev.txt
Copy-Item backend/.env.example backend/.env
backend/.venv/Scripts/python.exe -m uvicorn backend.main:app --reload
```

The health check is `http://localhost:8000/api/health`; interactive API documentation is `http://localhost:8000/docs`.

### Frontend

In a second terminal:

```powershell
cd frontend
npm install
npm run dev
```

If the API is not at `http://localhost:8000`, copy `frontend/.env.example` to `frontend/.env.local` and update `VITE_API_BASE_URL` before starting Vite.

Open the Vite URL printed in the terminal (normally `http://localhost:5173`). Build the frontend with `npm run build` from `frontend/`.

Run backend tests from the repository root:

```powershell
backend/.venv/Scripts/python.exe -m pytest backend/tests -q
```

## Environment variables

Copy `backend/.env.example` to `backend/.env` for a new checkout. If `backend/.env` already exists, add or update the storage variables below rather than overwriting local settings. The default `STORAGE_PROVIDER=local` needs no AWS credentials.

| Variable | Default | Purpose |
| --- | --- | --- |
| `FOOD_AI_PROVIDER` | `mock` | `mock`, `bedrock`, `huggingface`, or `moondream`; invalid values return an error. |
| `AWS_REGION` | `us-east-1` | AWS region for Bedrock and S3. |
| `AWS_PROFILE` | `festive-food-rescue` | AWS CLI profile for AWS service calls; a configured Bedrock bearer key takes precedence for Bedrock requests. |
| `AWS_BEARER_TOKEN_BEDROCK` | empty | Optional short-term Bedrock API key. Boto3 uses it only for Bedrock; it expires with its source AWS session, up to 12 hours. Keep it in ignored `backend/.env`, never in frontend or source control. |
| `DATABASE_PROVIDER` | `sqlite` | `sqlite` or `dynamodb`; DynamoDB errors stop requests and never fall back to SQLite. |
| `DYNAMODB_DONATIONS_TABLE` | `Donations` | Donation table name when DynamoDB is selected. |
| `DYNAMODB_NGOS_TABLE` | `NGOs` | NGO table name when DynamoDB is selected. |
| `SNS_ENABLED` | `false` | Set to `true` to publish state transition events to SNS. |
| `SNS_TOPIC_ARN` | empty | SNS topic ARN; required when SNS notifications are enabled. |
| `STORAGE_PROVIDER` | `local` | `local` or `s3`. |
| `GEOCODING_URL` | `https://nominatim.openstreetmap.org/search` | Geocoding service endpoint; configurable so the app can switch providers if needed. |
| `S3_BUCKET_NAME` | empty | Required for S3 mode. Example: `festive-food-rescue-images-510896226837-us-east-1-an`. |
| `BEDROCK_MODEL_ID` | empty | Required when provider is `bedrock`; use a model enabled for the AWS account and region. |
| `HF_TOKEN` | empty | Hugging Face user access token for Inference Providers; keep it in ignored local `backend/.env`. |
| `HF_MODEL_ID` | `Qwen/Qwen2.5-VL-3B-Instruct` | Hugging Face model ID for hosted image analysis. |
| `HF_ROUTER_URL` | `https://router.huggingface.co/v1/chat/completions` | Hugging Face Inference Providers chat endpoint. |
| `MOONDREAM_API_KEY` | empty | Moondream Cloud API key; keep it in ignored local `backend/.env`, never in frontend or source control. |
| `MOONDREAM_MODEL_ID` | `moondream3.1-9B-A2B` | Moondream Cloud vision model. |
| `MOONDREAM_API_URL` | `https://api.moondream.ai/v1/query` | Moondream Cloud query endpoint. |
| `FRONTEND_ORIGIN` | `http://localhost:5173` | Allowed browser origin for CORS. |
| `MAX_IMAGE_SIZE_MB` | `10` | Upload limit. |
| `VITE_API_BASE_URL` | `http://localhost:8000` | Optional frontend API base URL, set in `frontend/.env.local`. |

AWS credentials are read by the AWS SDK. For Bedrock, either use the AWS credential chain (including `AWS_PROFILE`) or set `AWS_BEARER_TOKEN_BEDROCK` to a short-term Bedrock API key in the ignored local `backend/.env`; Boto3 must be version 1.39.0 or newer. Short-term keys inherit the generating identity's permissions and expire with its session, up to 12 hours. Replace the value when it expires. `AWS_PROFILE` remains available to DynamoDB, S3, and SNS. Never put credentials in frontend files or source control. With `FOOD_AI_PROVIDER=bedrock`, missing model access or request errors are surfaced to the donor; the app does not fall back to mock mode.

### Hosted Qwen vision analysis through Hugging Face

This option sends the uploaded photo to Hugging Face Inference Providers, so it does not download model weights to the development computer. It requires an `HF_TOKEN` with inference permission. Hugging Face's current pricing documentation lists no included monthly Inference Provider credits for Free accounts; hosted inference may require purchased credits or a provider allowance. Check the account's current billing page before relying on free usage. [Hugging Face pricing](https://huggingface.co/docs/inference-providers/main/pricing).

Set and save these values in `backend/.env`, then restart FastAPI:

   ```env
   FOOD_AI_PROVIDER=huggingface
   HF_TOKEN=<your Hugging Face token>
   HF_MODEL_ID=Qwen/Qwen2.5-VL-3B-Instruct
   HF_ROUTER_URL=https://router.huggingface.co/v1/chat/completions
   ```

The backend sends the submitted image and donor-entered context to Hugging Face's chat-completions router and validates the JSON response with Pydantic. The request can fail if the token lacks inference access, the model has no available provider, or the account has no inference credits. Errors are surfaced; the app does not silently substitute mock results. Image analysis remains uncertain and does not determine food safety. Model details: [Qwen2.5-VL 3B on Hugging Face](https://huggingface.co/Qwen/Qwen2.5-VL-3B-Instruct).

### Hosted Moondream image analysis

Moondream Cloud analyzes the submitted image remotely; it does not download model weights to the development computer. Create an API key in the [Moondream Cloud Console](https://moondream.ai/c/cloud/api-keys) and keep it in the ignored `backend/.env`. The documented Standard plan currently lists $5 of free credits per month, followed by usage-based billing; check the account billing page for current terms. [Moondream quickstart](https://docs.moondream.ai/quickstart/) · [Cloud pricing](https://docs.moondream.ai/pricing/).

Set these values in `backend/.env` and restart FastAPI:

```env
FOOD_AI_PROVIDER=moondream
MOONDREAM_API_KEY=<your Moondream Cloud API key>
MOONDREAM_MODEL_ID=moondream3.1-9B-A2B
MOONDREAM_API_URL=https://api.moondream.ai/v1/query
```

The backend sends the image as a base64 data URL to Moondream's query endpoint, asks for structured food observations, and validates the returned object with Pydantic. Provider errors are surfaced and never silently replaced with mock analysis. Moondream image observations do not determine food safety; the deterministic safety screening remains authoritative.

### DynamoDB setup

SQLite remains the default and needs no AWS access. To use DynamoDB, configure the AWS CLI profile (or use the existing `festive-food-rescue` profile), create the two tables from the included schemas, and grant the profile the permissions below. The app seeds the fictional NGO catalog on startup using conditional writes and does not overwrite existing NGO data.

```powershell
aws dynamodb create-table --cli-input-json file://backend/infra/dynamodb-donations-table.json --region us-east-1 --profile festive-food-rescue
aws dynamodb create-table --cli-input-json file://backend/infra/dynamodb-ngos-table.json --region us-east-1 --profile festive-food-rescue
aws dynamodb wait table-exists --table-name Donations --region us-east-1 --profile festive-food-rescue
aws dynamodb wait table-exists --table-name NGOs --region us-east-1 --profile festive-food-rescue
aws dynamodb describe-table --table-name Donations --region us-east-1 --profile festive-food-rescue --query "Table.GlobalSecondaryIndexes[].IndexStatus"
aws dynamodb describe-table --table-name NGOs --region us-east-1 --profile festive-food-rescue --query "Table.GlobalSecondaryIndexes[].IndexStatus"
```

Confirm each listed index reports `ACTIVE` before starting the backend.

Set in `backend/.env` and restart FastAPI:

```env
DATABASE_PROVIDER=dynamodb
AWS_REGION=us-east-1
AWS_PROFILE=festive-food-rescue
DYNAMODB_DONATIONS_TABLE=Donations
DYNAMODB_NGOS_TABLE=NGOs
```

To continue using local SQLite, set `DATABASE_PROVIDER=sqlite`. DynamoDB mode never falls back to SQLite. The runtime does not create tables. The IAM profile needs `dynamodb:DescribeTable`, `GetItem`, `PutItem`, `UpdateItem`, `Query`, and `TransactWriteItems` on the Donations and NGOs tables. Query access also needs the index ARNs `arn:aws:dynamodb:us-east-1:<ACCOUNT_ID>:table/Donations/index/*` and `arn:aws:dynamodb:us-east-1:<ACCOUNT_ID>:table/NGOs/index/*`. Replace `<ACCOUNT_ID>` with your AWS account ID and scope the policy to those resources. Do not add public table policies.

Run either mode from the repository root in PowerShell:

```powershell
# SQLite local mode
$env:DATABASE_PROVIDER = "sqlite"
backend/.venv/Scripts/python.exe -m uvicorn backend.main:app --reload

# DynamoDB mode (after creating the tables and configuring the profile)
$env:DATABASE_PROVIDER = "dynamodb"
$env:AWS_REGION = "us-east-1"
$env:AWS_PROFILE = "festive-food-rescue"
backend/.venv/Scripts/python.exe -m uvicorn backend.main:app --reload
```

Donations uses `donation_id` as its primary key, `record-type-created-index` for paginated dashboard listing, and `ngo-capacity-status-index` for active NGO capacity reservations. NGOs uses `ngo_id` as its primary key and `record-type-ngo-index` to list the catalog without a table scan. Donation creation and NGO capacity reservation, and capacity release on terminal states, use DynamoDB transactions and conditional writes.

### SNS event notifications

SNS is disabled by default and is optional for local runs. Create a topic with the configured AWS profile:

```powershell
aws sns create-topic --name festive-food-rescue-events --region us-east-1 --profile festive-food-rescue
```

Copy the returned `TopicArn` into `SNS_TOPIC_ARN` in `backend/.env`, then set `SNS_ENABLED=true`. To use an email subscription for testing, subscribe an inbox you control:

```powershell
$topicArn = "arn:aws:sns:us-east-1:123456789012:festive-food-rescue-events" # use the ARN returned by create-topic
$testInbox = "you@example.com"
aws sns subscribe --topic-arn $topicArn --protocol email --notification-endpoint $testInbox --region us-east-1 --profile festive-food-rescue
```

Open the AWS confirmation email and confirm the subscription before expecting email delivery. Topic messages are broadcast event notices, **not donor-specific messages**; they contain only event type, donation ID, current status, food category, and timestamp. Do not add donor name, contact details, or pickup address to this topic. The application identity needs only `sns:Publish` scoped to the configured topic ARN. Topic creation and subscription management can be performed by an administrator and do not need to be granted to the application. Set `SNS_ENABLED=false` to disable publishing.

Run SNS tests with the backend suite:

```powershell
backend/.venv/Scripts/python.exe -m pytest backend/tests -q
```

SNS tests use mocked Boto3 calls; they do not contact AWS or verify real subscription delivery. Publishing errors are logged and do not undo a committed donation transition.

### AWS CLI profile and S3 setup

Configure the named CLI profile once (or use your existing profile):

```powershell
aws configure --profile festive-food-rescue
aws sts get-caller-identity --profile festive-food-rescue --region us-east-1
```

Set these values in `backend/.env` to use the supplied bucket:

```env
STORAGE_PROVIDER=s3
AWS_REGION=us-east-1
AWS_PROFILE=festive-food-rescue
S3_BUCKET_NAME=festive-food-rescue-images-510896226837-us-east-1-an
```

The profile needs `s3:PutObject` and `s3:GetObject` for `arn:aws:s3:::festive-food-rescue-images-510896226837-us-east-1-an/donations/*`. Keep S3 Block Public Access enabled; the app does not set an ACL. Restart FastAPI after editing `.env`. Use `STORAGE_PROVIDER=local` to switch back; local images remain under `backend/uploads/`.

`GET /api/rescue/donations/{id}/image` redirects to local image serving or a presigned S3 GET URL that expires after five minutes. S3 image failures return a 502 response, and the dashboard can still load donation records if image signing is unavailable. Presigned URL access requires object read permission; see the [Boto3 presigned URL guide](https://docs.aws.amazon.com/boto3/latest/guide/s3-presigned-urls.html).

## Demo data and matching

The eight fictional organizations in `backend/data/ngos.json` use approximate Chennai and Bengaluru coordinates, fictional `.invalid` contact addresses, sample capacity, food categories, daily opening windows, and pickup radii. The Saidapet and Koramangala entries are seeded for local workflow demonstrations; none of the organizations are real. The donor enters an address, and the backend resolves coordinates with Nominatim before both preview matching and donation confirmation. Missing or unresolvable addresses return an error and never use default coordinates. Successful lookups are cached in process memory. Requests are user-triggered and spaced at least one second apart, with a descriptive User-Agent. Nominatim is a limited public service; see its [usage policy](https://operations.osmfoundation.org/policies/nominatim/). The UI attributes address lookup to OpenStreetMap contributors. Matches are deterministic: inactive, too-distant, category-incompatible, over-capacity, or deadline-infeasible organizations are excluded. Remaining demo matches are ranked by distance, then available capacity. Active open, accepted, and picked-up donations reserve demo capacity. One serving is estimated as 0.4 kg for capacity screening; this is an MVP assumption, not a universal serving size.

The donor chooses a match and submits the request, which creates an `OPEN` record. The recommended demo NGO can accept or decline it. A simulated volunteer can claim an accepted request; only that volunteer can mark it picked up and delivered. SQLite uses conditional writes; DynamoDB uses conditional updates and transactions to prevent duplicate acceptance, duplicate claims, and invalid transitions. Expired open or accepted requests are marked `EXPIRED` when donation lists, detail, dashboard, or actions are read.

Dashboard impact numbers come from stored donation records. Estimated meals count only delivered records and use a rough estimate of 2.5 meals per kg or the supplied serving count; this is not a claim of real food saved.

## Food analysis modes

- **Mock:** uses donor-entered category/name to create a visibly simulated analysis. It does not inspect image pixels. Use it to exercise the local workflow without AWS access.
- **Hugging Face:** sends the actual image to hosted Qwen2.5-VL Inference Providers. It avoids local model downloads; availability and cost depend on the account's provider credits and the model's hosted providers.
- **Bedrock:** sends the actual image and relevant donor-submitted context to the configured multimodal model using the Converse API. Output is parsed and validated as Pydantic data. Predictions remain suggestions for donor confirmation; the photo cannot establish exact quantity, ingredients, allergens, or handling safety.

## Food-safety limitations

The Python screening code is deterministic and independent of the AI provider. It never declares food safe. It can return `ELIGIBLE_FOR_MATCHING`, `NEEDS_REVIEW`, or `NOT_ELIGIBLE`; only the first can proceed to matching, and even that is not a safety certification.

For conservative screening of perishable leftovers, the implementation follows the FDA consumer guidance: refrigerate food left at ordinary room temperature within two hours, shorten that to one hour when ambient temperature is above 90°F (32.2°C), keep cold food at or below 40°F (4.4°C), and hold hot food at or above 140°F (60°C). The screen also rejects refrigerated leftovers reported as older than four days, consistent with the upper end of the FoodSafety.gov general leftover storage chart. Room-temperature reports above the time limit are rejected. Missing or concerning storage temperature/history triggers review when exposure duration is not established; unknown food category or storage method also triggers review. For room-temperature reports, the entered temperature is interpreted as ambient temperature; for refrigerated/hot reports, it is the reported holding temperature. This is donor-reported and not independently measured. Continuous handling history is donor-reported. Local requirements and food types may require stricter rules.

FDA guidance: [Serving Up Safe Buffets](https://www.fda.gov/food/buy-store-serve-safe-food/serving-safe-buffets) and [Handling Food Safely While Eating Outdoors](https://www.fda.gov/food/buy-store-serve-safe-food/handling-food-safely-while-eating-outdoors). Refrigerated leftover limits: [FoodSafety.gov Cold Food Storage Chart](https://www.foodsafety.gov/food-safety-charts/cold-food-storage-charts).

## API

- `GET /api/health`
- `POST /api/rescue/analyze` — multipart `image` and `submission_json`; returns analysis, safety screen, ranked matches, and draft brief.
- `POST /api/rescue/donations` — validates and stores donor-confirmed submission, image, and selected NGO; creates `OPEN` request.
- `GET /api/rescue/donations` and `GET /api/rescue/donations/{id}`
- `GET /api/rescue/donations/{id}/image` returns a local image or a short-lived presigned S3 redirect.
- `GET /api/rescue/donations/{id}/matches`
- `POST /api/rescue/donations/{id}/accept` and `/reject`
- `POST /api/rescue/donations/{id}/claim`
- `POST /api/rescue/donations/{id}/status` — `PICKED_UP` or `DELIVERED`.
- `GET /api/rescue/ngos`
- `GET /api/rescue/dashboard/stats`

## Current implementation status

The local donor-to-delivery workflow is implemented with mock analysis by default, optional hosted Hugging Face Qwen or Bedrock providers, SQLite by default with optional DynamoDB persistence, selectable local or S3 image storage, address geocoding, seeded matching data, a data-backed dashboard, and optional SNS event publishing. Backend tests mock S3, geocoding, DynamoDB, and SNS calls and do not access AWS or call Nominatim. Real DynamoDB and SNS use require the configured resources and profile permissions; live SNS delivery has not been verified. Hosted Hugging Face inference requires an available model provider and credits or provider allowance; Bedrock access requires AWS-side model enablement and credentials. No real NGO dispatch, volunteer identity, donor-specific email, authentication, or production deployment is included.

## Future AWS deployment

S3 image storage, a DynamoDB provider, and SNS event publishing are available through adapters. Future work can add donor-specific delivery through SES or another appropriate channel, Lambda/API Gateway execution, and Amplify hosting. Configure CORS and model access for deployment, then add authentication, authorization, retention controls, and operational monitoring before handling real donor data.
