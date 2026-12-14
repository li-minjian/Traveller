# Traveller shared DEV

## Architecture and access

The [public Traveller application](https://traveller-vs.vercel.app/) is built from protected `main`. The old deployment-branch preview is retained for historical use and is no longer the release source. The browser calls relative `/api/v1/` URLs. A Vercel function in Frankfurt exchanges its Preview OIDC
identity for a short-lived Google ID token and calls the `shared-dev` tag on the
private Cloud Run service `traveller-git`. Django and Main-Agent run in that
service. Django uses its Cloud Run identity to call the private
`traveller-journey-planner` service. Both services and the `traveller-migrate`
job run in `bpvs-traveler` (`95404614849`), in `europe-west1`.

The dedicated Neon Free project `nameless-wind-91311330` runs in Frankfurt.
Django uses the pooled PostgreSQL endpoint, and the migration job uses the
corresponding direct endpoint. Both use certificate and hostname verification
with `sslmode=verify-full`. The migration job and Django currently share the
dedicated DEV database role and the backend runtime identity.

Team members sign in with Vercel or use the revocable branch link from the
Vercel Share dialog. Share that link privately. Each signed, secure browser
cookie scopes reads and writes to sessions created by that browser. The app
has browser-level ownership and no cross-device account mapping.

The DEV agent uses `LLM_PROVIDER=offline` and the planner uses
`FLIGHT_PROVIDER=dummy`. The chat and flight cards use hosted API responses
with simulated flight data. Flight offers from the dummy provider display **Simulated flight**. The live pilot verified five labels and restored the same conversation after reload. The itinerary and map still use sample data.
The public application uses the configured hosted provider profile. Explicit Demo builds remain available; the earlier offline/dummy pilot described above is historical.

## Kurzübergabe fürs Team

1. Issue auswählen, auf einem Feature-Branch arbeiten und einen PR öffnen. Unter **Checks → Traveller CI** Fehler prüfen und offene Review-Gespräche auflösen. Bei grünem **Quality Gate** auf aktueller Basis per Squash mergen. Peer-Review bleibt empfohlen.
2. Nach dem Merge und erfolgreicher Push-CI auf `main` startet der Cloud-Run-Rollout automatisch. Es gibt keinen Sync-PR mehr. Der exakte geprüfte Commit wird weiterhin durch Workload Identity Federation und den Deployment-Lease abgesichert.
3. Bei aktiviertem Public-Profil folgt der `public`-Tag der erfolgreich bereitgestellten Django-Revision. Vercel veröffentlicht weiterhin automatisch von `main`. Frontend und Backend werden unabhängig gebaut; während eines Rollouts kann es kurzzeitig unterschiedliche Versionen geben. Die gemeinsame API, Datenbank und der Planner werden durch den bestehenden Smoke-Test geprüft.
4. Bei Fehlern Issue, Commit, Schritte zum Nachstellen und den **Traveller CI**-Lauf angeben. Die Projektverantwortung prüft den Cloud-Build-Nachweis und behebt gegebenenfalls die Release-Sperre. Private Einladungslinks und Zugangsdaten bleiben außerhalb von GitHub.

## IAM and configuration

Service account names below refer to identities in `bpvs-traveler`.

| Identity | Verified binding or resource access |
| --- | --- |
| `traveller-ci` | `roles/artifactregistry.writer` on `cloud-run-source-deploy`. `roles/run.developer` on the two DEV services and migration job. `roles/iam.serviceAccountUser` on the backend and planner runtime accounts. |
| `traveller-ci` | Project-level `roles/logging.logWriter` and custom role `travellerCloudBuildTriggerRun` containing only `cloudbuild.builds.create`. The self-scoped `roles/iam.serviceAccountUser` is also present. These last two grants were applied during the trigger investigation. |
| `traveller-ci` | `roles/developerconnect.readTokenAccessor` via a condition matching the tag on connection `connection-bvqlzta`. Its single listed link is `li-minjian-Traveller`. The scope follows the connection tag, so adding links there would expand source access. |
| `traveller-backend` | `roles/run.invoker` on Journey Planner and `roles/secretmanager.secretAccessor` on the backend signing key and DEV database password. The migration job runs as this identity. |
| `traveller-planner` | `roles/secretmanager.secretAccessor` on the planner signing key. |
| `traveller-vercel` | `roles/run.invoker` on Django. The Vercel Preview principal receives `roles/iam.serviceAccountOpenIdTokenCreator` only on this account. |
| Google-managed Cloud Build service agent | `roles/cloudbuild.serviceAgent` on the project, distinct from the account executing builds. |

The active `traveller-vercel/vercel-preview` provider accepts team-issued
tokens with audience `https://vercel.com/min-s-projects118` and checks the
Vercel team ID, Traveller project ID, and `preview` environment. The provider
condition is project- and environment-scoped. The backend configuration
variables are scoped to the DEV branch in Vercel. The branch has one shareable
link, and the Vercel project has zero automation-bypass entries.

The branch Preview uses `TRAVELLER_BACKEND_URL` for the tagged route,
`TRAVELLER_BACKEND_AUDIENCE` for the canonical service origin,
`TRAVELLER_WIF_AUDIENCE` for the provider resource with the
`//iam.googleapis.com/` prefix, and `TRAVELLER_CALLER_SERVICE_ACCOUNT` for
the token target. Secret Manager supplies pinned versions of the Django keys
and database password to the relevant runtime. Keep token values, passwords,
and guest URLs out of Git, issue descriptions, and logs.

## Optional Gemini inference

Shared DEV remains offline until the `shared-dev` GitHub environment sets
`DEV_LLM_PROVIDER=gemini` and explicitly selects `DEV_LLM_MODEL`. The release
configures the standard Gemini endpoint for the existing GCP project and uses
Application Default Credentials of the Django Cloud Run service account. The
runtime identity needs only `aiplatform.endpoints.predict` for inference.
No API key or Secret Manager reference is passed through Cloud Build. The
migration job and Journey Planner use their existing configuration.

Select `gemini-3.8-flash` for the live release. This model uses LOW thinking.
The initial Gemini profile uses the fixed form flow, disables alternative
searches, and limits calls to one attempt, 200 seconds per request (bounded by the remaining turn budget), and 4,096
output tokens. The application logs separate input, output and reasoning
token counts when the provider reports them. To return to offline mode, unset the model and set
`DEV_LLM_PROVIDER=offline` before the next approved release, or restore the
previous Django revision through the existing rollback procedure.

## Optional private Flight Service

Shared DEV uses dummy flights unless the `shared-dev` GitHub environment sets
`DEV_FLIGHT_PROVIDER=flight-service` and
`DEV_TRAVELPAYOUTS_TOKEN_SECRET_REF=traveller-travelpayouts-token:<numeric version>`.
The referenced version must be enabled. Cloud Build deploys the Flight Service
before the Planner. The Planner uses its existing identity to obtain an ID
token for the Flight Service HTTPS origin. Only the Flight Service container
gets the token value, as `TRAVELPAYOUTS_API_TOKEN`.

Before enabling this profile, provision the private
`traveller-flight-service` in the same project and region with invoker IAM
enforced. Grant the existing Planner identity the service's invoker role.
Give the dedicated `traveller-flight` runtime access to this Secret only.
The existing Cloud Build identity needs the Flight Service deploy and service
IAM read permissions, act-as for the Flight runtime, and permission to read the
selected Secret version's metadata. Do not give the build identity token
payload access. Verify that project-level IAM does not grant public invocation.

Validate a real response with `provider=travelpayouts` and preserve the service's
price estimate and availability indicators. To restore sample flights, unset
the Secret reference and set `DEV_FLIGHT_PROVIDER=dummy` for the next release,
or restore the previous Planner and Django revisions and the Django
`shared-dev` tag through the existing rollback procedure.

## Optional private Places Service

Set `DEV_PLACES_PROVIDER=places-service` to build and deploy the private
Places Service before the Planner. It reads open sources with the Traveller
user agent. This profile also enables Photon address search in the Planner.
It requires the dedicated Places runtime and the Planner as a service
invoker. Places uses no provider secret. Local journey routing remains
estimated while published Transitous service requirements are outstanding.
`DEV_PLACES_PROVIDER=dummy` restores the deterministic profile.

## Optional private MCP server

Set `DEV_MCP_ENABLED=true` with Gemini and the private Places Service.
Deploy Places and Planner before MCP, then Django. The Django identity alone
invokes MCP. Its dedicated runtime invokes Planner and Places with a
service-scoped binding and has no Secret Manager access. Cloud Run requires
IAM at each hop.

Start with `DEV_AGENT_MODE=form`. Switch to `auto` after runtime acceptance
of tool discovery and invocation. The hosted profile uses the backend defaults:
four tool rounds, no separate total tool-call cap, and the existing fallback
for failed reply generation or tool-led conversation. The 260-second synchronous
HTTP turn budget and public usage limits remain in place. Form mode remains
available without changing Gemini credentials or deleting any services.

## Public Vercel Production

Use the existing same-origin proxy with Production-only values of
`TRAVELLER_BACKEND_URL`, `TRAVELLER_BACKEND_AUDIENCE`, `TRAVELLER_WIF_AUDIENCE`
and `TRAVELLER_CALLER_SERVICE_ACCOUNT`. Restrict Google federation to the
Traveller Vercel project and its Production subject. Keep Preview federation,
its caller identity and deployment protection separate. Include the
`public` tag's hostname in `DEV_BACKEND_HOST` before building the backend.
With `DEV_PUBLIC_ACCESS=true`, the Cloud Build release advances the `public` tag to the same successfully staged revision as `shared-dev`. The service remains IAM-protected.

The Production build requires all four proxy settings. Explicit Demo
deployments use `TRAVELLER_DEPLOYMENT_MODE=demo`. Vercel automatically publishes `main`; the backend release is independently gated by its push CI. Use the previous Vercel deployment for frontend
rollback and the existing revision procedures for the private services.

Set `DEV_PUBLIC_ACCESS=true` on the real Flight and Gemini/MCP auto profile.
The anonymous proxy forwards the Vercel client address for a shared PostgreSQL
write limit. Only its keyed hash is stored. Defaults are 12 writes per minute
per client, 100 chat requests per UTC day and 800 per UTC month across clients.
Set `DEV_EXTERNAL_PROVIDERS_DISABLED=true` in the protected release environment
to pause new Agent turns, with existing conversations still readable. The
monthly Cloud Billing budget remains an alert.

## Deploy a pinned release

Automatic GitHub Actions deployment is the normal backend release path. For
operator recovery, the verified fallback is a manual, SHA-pinned regional Cloud
Build submission. Start from a clean checkout of the reviewed commit on
`feature/cloud-run-deployment`. Set `dev_sha` to that full SHA. Prepare
`dev_pooled_host`, `dev_direct_host`, `dev_db_user`, and `dev_db_name` from
the existing approved DEV configuration. The current Google Cloud operator
needs build submission permission and act-as on `traveller-ci`. Use the
`cloudbuild.yaml` from the same commit being submitted.

```bash
gcloud builds submit \
  projects/bpvs-traveler/locations/europe-west1/connections/connection-bvqlzta/gitRepositoryLinks/li-minjian-Traveller \
  --project=bpvs-traveler --region=europe-west1 \
  --revision="$dev_sha" --config=cloudbuild.yaml \
  --service-account=projects/bpvs-traveler/serviceAccounts/traveller-ci@bpvs-traveler.iam.gserviceaccount.com \
  --substitutions="^|^COMMIT_SHA=$dev_sha|_DEPLOY_DEV=true|_DB_HOST=$dev_pooled_host|_MIGRATION_DB_HOST=$dev_direct_host|_DB_USER=$dev_db_user|_DB_NAME=$dev_db_name|_BACKEND_HOST=traveller-git-3suqik5hma-ew.a.run.app,shared-dev---traveller-git-3suqik5hma-ew.a.run.app" \
  --async
```

The Cloud Build file defaults to building and publishing images only.
The command above opts into DEV deployment. Update the pinned secret-version
substitutions when an approved rotation requires it. The build pushes both
commit-tagged images to the existing registry, waits for the migration job, then
deploys the planner and the Django revision. A failed image build or migration
prevents the rollout steps from running. The planner switches first, so keep
planner changes compatible with the previously serving backend. Django uses
`--no-traffic --tag=shared-dev` and leaves the service's default traffic alone.
Use one deployment at a time, and record the build ID, image digests, migration
execution, and ready revisions before running the guest checks.

## Native Cloud Build trigger investigation

The initial failure was source access. Build
[`40c17782`](https://console.cloud.google.com/cloud-build/builds;region=europe-west1/40c17782-cd70-42fa-bd3d-aa3e741b8433?project=95404614849)
failed while fetching the read token under the Compute Engine service account.
By the pinned retry [`e88db3de`](https://console.cloud.google.com/cloud-build/builds;region=europe-west1/e88db3de-a2c6-4c6e-8086-b123d316dd00?project=95404614849)
that account had the project-level token role, the checkout succeeded, and the
inline configuration failed on the missing root `Dockerfile`. The dedicated
CI identity later fetched the same Developer Connect link in source probe
[`479d56ae`](https://console.cloud.google.com/cloud-build/builds;region=europe-west1/479d56ae-553b-4327-aef8-3a62e2901b7d?project=95404614849)
and in the full pinned deployment below.

The remaining 403 occurs during trigger administration. Audit entries for
`UpdateBuildTrigger` at 21:33:40 UTC and `CreateBuildTrigger` at 21:52:15 UTC
on 24 November show the human CLI principal passing
`cloudbuild.builds.create`. The control plane then returned status code 7
against the proposed `traveller-ci` service account. The entries contain no
denied permission name. Historical trigger-run entries also show the legacy
`95404614849@cloudbuild.gserviceaccount.com` as an internal API caller. The
actual historical build execution account was
`95404614849-compute@developer.gserviceaccount.com`.

On 30 November, Policy Troubleshooter returned `CAN_ACCESS` for the human
operator's act-as on both accounts, the dedicated runner's self act-as, and the
runner's project-level `cloudbuild.builds.create`. The successful scoped
source fetch and rollout separately prove execution-time access. These checks
leave the precise trigger validator denial unresolved. Preserve the current
bindings until a named permission or policy condition is evidenced. Google
documents the caller, service agent, and execution account separately.
[Trigger account permissions](https://docs.cloud.google.com/build/docs/cloud-build-service-account#build_triggers)
[User-managed build identities](https://docs.cloud.google.com/build/docs/securing-builds/configure-user-specified-service-accounts)

The original trigger `f3104fff-f432-4787-a45e-a57f8c629f3c` is disabled in
place. Its retained configuration targets `main` using the default Compute Engine account and an inline root-Dockerfile
build. The old deploy step has no `--no-traffic` flag. Keep the trigger disabled. Current broad grants on the default account remain in place pending
dependency review. The audit trail can be revisited in Logs Explorer by
filtering `protoPayload.serviceName="cloudbuild.googleapis.com"` and the
`CreateBuildTrigger` and `UpdateBuildTrigger` method suffixes.

## GitHub Actions with Workload Identity Federation

GitHub Actions is a viable submit-only alternative. It would call the already
verified Cloud Build submission path with a reviewed, exact SHA and keep
`traveller-ci` as the build executor. This bypasses trigger administration and
keeps the existing registry, migration job, and deployment logic. Giving the
GitHub identity direct Cloud Run, Artifact Registry, and secret roles would
duplicate the build executor's access.

Actions are enabled. Repository ID `1418649544` and owner ID `211904136`
scope the separate GitHub OIDC provider. The `shared-dev` environment must allow exactly protected `main` after the cutover. The GitHub WIF provider condition must likewise trust `main` instead of the legacy deployment branch, preserving the existing repository, owner, workflow and environment restrictions. It uses technical checks and zero
required reviewers. The public Vercel demo is held on its existing deployment
during the merge window by the production-only build guard on `main`.

[PR #155](https://github.com/li-minjian/Traveller/pull/155) installs the
dispatch workflow and describes the pilot. The workflow checks the protected
DEV ref and successful push CI for the exact tip SHA before it can request
short-lived credentials. Start with identity-only mode and enable a live
submission only after explicit authorization for that SHA. Keep PR and fork
events outside the deployment job. Serialize deployments until the submitted
Cloud Build reaches a terminal state and leave active migrations running.
[GitHub workflow events](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows)

Use a dedicated submitter identity with federation access only from that
workflow, the documented Cloud Build create/get permissions needed by the pilot,
and act-as only on `traveller-ci`. Cloud Build create is project-scoped and can
submit arbitrary build requests. Before granting it, explicitly verify whether
the submitter can select the legacy/default build account or other identities,
and restrict the workflow's admitted principals and write access accordingly.
A test must show that the trusted workflow can deploy, and that other branches,
forks, and unintended execution accounts are denied. Record an Actions run,
Cloud Build ID and provenance, migrations, new revisions, a guest smoke test,
and rollback before retiring the pinned workflow. The one-SHA rollout and rollback were verified as recorded below. The pilot grant was removed. Permanent operation is recorded below.
[Google Cloud federation guide](https://docs.cloud.google.com/iam/docs/workload-identity-federation-with-deployment-pipelines)
[GitHub Actions OIDC](https://docs.github.com/en/actions/concepts/security/openid-connect)
[Cloud Build IAM permission caveats](https://docs.cloud.google.com/build/docs/iam-roles-permissions)

## Release and acceptance evidence

Verified live on 30 November 2026.

| Check | Result |
| --- | --- |
| Source | [`b66580042ed911b70787d7e95739893a7883904d`](https://github.com/li-minjian/Traveller/commit/b66580042ed911b70787d7e95739893a7883904d). The live branch pointed to this SHA and `main` pointed to `66c5ad8c28d4580a322653ca46f8bcda45a22f3d`. |
| Build | [`ce248cc4-499d-4458-9ccc-8ff88c6bb1f7`](https://console.cloud.google.com/cloud-build/builds;region=europe-west1/ce248cc4-499d-4458-9ccc-8ff88c6bb1f7?project=95404614849), success in 2m 23s. |
| Backend | `traveller-git-00006-nik` at `shared-dev`, digest `sha256:a58762b5de3bfcef5e5cbdb99a45c4f029bd6b81f66111f31f6dc8e39811e334`. |
| Planner | `traveller-journey-planner-00003-hdk`, digest `sha256:b9e61ec32be56c7191e0e1da47216f1a7fc117d815a846a53ecc5ab8f400fb94`. |
| Migration | `traveller-migrate-x69m5`, one successful task. |
| Vercel | Preview `dpl_EMP7gDmBHuusrkg3od4V8EVPXc7E` Ready. Public deployment `dpl_2KNE2N8XzY5f5QrEEvBJbCTofbcd` Ready. Demo and its MSW worker both returned 200. |
| Guest E2E | With no Google credentials, health 200 with PostgreSQL OK, session and turns 201, agent clarification, 30 places, five dummy flight results, and four persisted messages plus matching Trip State on separate reads. |
| Negative cases | Bare preview API 401, direct unauthenticated Cloud Run requests 403 on both services, cross-origin POST 403, and three reads of another client's session 404. |

The original 24 November Chrome check additionally verified flight cards and
reload. The 30 November checks used fresh HTTP clients against the hosted
preview. They did not restart a service or alter serving traffic.

## Verified GitHub Actions live pilot (30 November 2026)

| Evidence | Verified result |
| --- | --- |
| Source and authorization | Protected DEV commit `e10bfdcec913a3ba0894f398f0fa82a2ad0ac38e` passed [push CI](https://github.com/li-minjian/Traveller/actions/runs/46431603119). The [live workflow](https://github.com/li-minjian/Traveller/actions/runs/46436034644) federated keylessly. Effective permissions limited act-as to `traveller-ci`. |
| Build | Regional Cloud Build `b9e4e996-3d79-4cae-9d79-40656a617db0` succeeded. Its Developer Connect source and `COMMIT_SHA` matched the exact SHA; executor was `traveller-ci`, with no trigger ID. |
| Migration | `traveller-migrate-zjpjv` completed one successful task before the new revisions were created. The backend migration files matched the prior serving SHA. |
| Django | `traveller-git-00009-yat`, `sha256:56e29a48d0e2d985b7220f7b1d41ed4495d98f42221ea110f7271886b5abfac7`. The `shared-dev` tag serves this revision. Default traffic remains on `traveller-git-00002-nb7`. |
| Planner | `traveller-journey-planner-00004-btm`, `sha256:a95f2b21c6ad9c7d1893ae22b34f8eb8cceb06ad4ae4dce6e3f38d2a7f7fdeb6`. The latest revision serves 100%. Both running digests matched Artifact Registry. |
| Preview and isolation | The protected Preview at the exact SHA displayed five **Simulated flight** labels and restored the chat on reload. Two independent app-owner cookies proved message and Trip State persistence and three cross-owner HTTP 404s. Direct anonymous Cloud Run health returned HTTP 403. |
| Rollback and restoration | Planner traffic moved to `traveller-journey-planner-00003-hdk` and the Django tag to `traveller-git-00006-nik`. The existing test sessions and smoke checks passed. Traffic was restored to both validated new revisions, the same migration stayed latest, and smoke checks passed again. |
| Public demo and cleanup | The public alias stayed on `dpl_2KNE2N8XzY5f5QrEEvBJbCTofbcd`; the home page and mock worker returned 200. The legacy trigger remains disabled. At the end of the pilot, the provider and live switch were disabled and both temporary build bindings were removed. The Vercel CLI probe's generated automation bypass was revoked and the project was verified to have zero automation bypasses. |

See the [permanent configuration in the pilot runbook](CD_PILOT.md) for the permanent IAM configuration and recovery procedure.

## Permanent deployment acceptance (30 November 2026)

- PR #159 merged at `691fe1a80219c8a5b597aba074fa2dd2a9c843c3` and passed [main push CI](https://github.com/li-minjian/Traveller/actions/runs/46443710363). [Sync PR #160](https://github.com/li-minjian/Traveller/pull/160) passed [full PR CI](https://github.com/li-minjian/Traveller/actions/runs/46444090942) and preserved the exact main tree at DEV commit `dff2e86034e24162e40181d691a984c2aecf2578`.
- The initial DEV push passed with deployment disabled. [Attempt 2 of the same push](https://github.com/li-minjian/Traveller/actions/runs/46444436132/attempts/2) ran the full Quality Gate, automatically invoked the reusable workflow, acquired the exact-SHA lease, authenticated through WIF, passed smoke tests and released the lease.
- Regional Cloud Build `b4591226-67cd-40c7-b8ef-61d9bd300b50` matched the Developer Connect source SHA and `COMMIT_SHA`, used only `traveller-ci`, and had no trigger ID. Migration `traveller-migrate-9zwh6` completed before the two ready revisions were created.
- Django `shared-dev`: `traveller-git-00012-keg` (`sha256:c47c551a4bdac198485f3645be6a5fa78e50f3d9496c699fa394ba7b690f19e9`). Planner 100%: `traveller-journey-planner-00005-rvz` (`sha256:c12b29213f31d9df10170c2886e5504914878b5dc49acba68b6608e9124aaa9d`). Both digests matched Artifact Registry. Django default traffic stayed on `traveller-git-00002-nb7`.
- The protected Preview for the exact DEV SHA was ready and answered the signed-in browser health check. Independent app-owner checks verified saved messages and Trip State, anonymous backend access returned 403, and cross-owner reads returned 404. The demo stayed on `dpl_2KNE2N8XzY5f5QrEEvBJbCTofbcd`. Its page and mock worker returned 200.
- Both enable switches are on. The existing provider now uses the permanent exact protected-ref and workflow condition. Only the permanent two-permission build role and scoped act-as remain for the submitter. The pilot's expiring grants and one-SHA condition are gone. The legacy Cloud Build trigger remains disabled.

One successful automatic deployment consumed 2m25s of Cloud Build time. At the published default-pool e2-standard-2 rate that is about $0.014 before allowances, logging or egress. The build allowance is shared by billing account. Registry storage, Neon and Vercel retain separate limits. Keep rollback digests, batch unrelated changes in one sync, and review usage as the team scales. [Cloud Build pricing](https://cloud.google.com/build/pricing) · [Artifact Registry storage pricing](https://cloud.google.com/artifact-registry/pricing) · [Neon pricing](https://neon.com/pricing) · [Vercel Hobby limits](https://vercel.com/docs/plans/hobby)

## Rollback, pause, and cost

The private backend tag was moved from `traveller-git-00006-nik` to
`traveller-git-00005-joz` and back on 24 November, with successful health checks.
Use `gcloud run services update-traffic traveller-git
--update-tags=shared-dev=REVISION` in the DEV project and region to restore a
known-good revision. If the associated planner needs restoring, use
`gcloud run services update-traffic traveller-journey-planner
--to-revisions=REVISION=100`. Verify the protected preview afterward. For a
frontend rollback, redeploy a known-good source as a protected Preview.
An application rollback does not reverse database migrations.

When upgrading from the last Shared DEV snapshot at planning migration
`0004`, keep the database defaults on the new required PlanningSession
columns. The old Django revision can then keep inserting guest sessions
while migrations `0005`–`0014` run and during an application rollback.
The six amended migrations had yet to run on Shared DEV. Migration
`0014_rolling_session_defaults` reconciles databases that had already
applied their earlier definitions and preserves existing values.
Rehearse the transition against PostgreSQL before moving the DEV tag.

Pause automatic DEV releases by setting `DEV_AUTO_DEPLOY_ENABLED=false`. To pause manual dispatch as well, set `DEV_DEPLOY_ENABLED=false` on the environment. Check for active Cloud Builds and reconcile the lease before resuming. Pause operator-pinned submissions separately. To pause teammate access,
revoke the branch link in Vercel and keep Preview protection enabled. Restricting
all owner access or removing the private tag requires a separately coordinated
change. Keep the legacy Cloud Build trigger disabled and main production builds skipped until the public release policy is decided.

Both serving services scale to zero at idle and use 1 vCPU, 512 MiB, concurrency
4, and a two-instance cap per revision. The registry reported 254.864 MB after the first automatic deployment on
30 November. Monitor Cloud Build minutes, image storage and retention,
Cloud Logging volume, Secret Manager versions and accesses, cross-cloud egress,
and Neon compute, storage, and transfer quotas. Retain the images needed for
rollback. Free allowances are shared or plan-dependent, and account-wide charges
were not verified. [Google Cloud free allowances](https://docs.cloud.google.com/free/docs/free-cloud-features)
