# Traveller shared DEV

## Architecture and access

The [protected Vercel branch preview](https://traveller-git-feature-cloud-run-deployment-min-s-projects118.vercel.app/)
is built from `feature/cloud-run-deployment`. The browser calls relative
`/api/v1/` URLs. A Vercel function in Frankfurt exchanges its Preview OIDC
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
The [public demo](https://traveller-vs.vercel.app/) uses MSW. A review preview
without branch-scoped backend configuration also falls back to MSW.

## Kurzübergabe fürs Team

1. Ein Issue auswählen, auf einem Feature-Branch arbeiten und einen Pull Request öffnen.
2. Im PR **Checks → Traveller CI** öffnen. Fehler beheben und offene Review-Gespräche auflösen. Bei grünem **Quality Gate** auf aktueller Basis per Squash mergen. Peer-Review ist empfohlen.
3. Zum gemeinsamen Testen die geschützte Shared-DEV-Preview mit dem freigegebenen Team-Zugang öffnen. Bei fehlendem Zugriff die Projektverantwortung fragen. Cloud-Konten und Datenbankzugänge sind dafür nicht erforderlich.
4. Bei einem Fehler Issue, Commit, Schritte zum Nachstellen und den CI- oder Deployment-Lauf angeben. Private Zugangslinks und Zugangsdaten gehören nicht ins Issue.

Die öffentliche Demo ist die separate MSW-Demo. Shared DEV verwendet die gemeinsame API und Datenbank mit simulierten Flugangeboten. Der manuelle WIF-Rollout und Rollback sind verifiziert. Für den dauerhaften Ablauf können Teammitglieder mehrere Änderungen nach `main` bündeln und nach grüner Push-CI mit `bash ci/prepare-dev-sync.sh` einen normalen Sync-PR nach DEV öffnen. Nach dessen Merge folgt bei aktivierter Automatisierung der Rollout automatisch auf den grünen DEV-Quality-Gate. Deployment-Probleme im Issue mit dem fehlgeschlagenen Actions-Lauf melden. Der gepinnte Build bleibt der Wiederherstellungsweg der Projektverantwortung.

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

## Deploy a pinned release

The supported backend release path is a manual, SHA-pinned regional Cloud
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
build. No DEV replacement exists. The old deploy step has no `--no-traffic`
flag. Keep the trigger disabled while the integration PRs are being merged. Current broad grants on the default account remain in place pending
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
scope the separate GitHub OIDC provider. The `shared-dev` environment allows
exactly `feature/cloud-run-deployment`. It uses technical checks and zero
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
and rollback before retiring the pinned workflow. The one-SHA rollout and rollback were verified as recorded below. The provider and live switch are disabled between approved deployments.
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
| Public demo and cleanup | The public alias stayed on `dpl_2KNE2N8XzY5f5QrEEvBJbCTofbcd`; the home page and mock worker returned 200. The legacy trigger remains disabled. The WIF provider and live switch are disabled and both temporary build bindings were removed. The Vercel CLI probe's generated automation bypass was revoked and the project was verified to have zero automation bypasses. |

See the [permanent configuration in the pilot runbook](CD_PILOT.md) for the approval and recovery procedure.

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

Pause DEV releases by stopping pinned submissions. To pause teammate access,
revoke the branch link in Vercel and keep Preview protection enabled. Restricting
all owner access or removing the private tag requires a separately coordinated
change. Before merging either integration PR, verify that the legacy Cloud Build
trigger is disabled and production builds from `main` are temporarily skipped.

Both serving services scale to zero at idle and use 1 vCPU, 512 MiB, concurrency
4, and a two-instance cap per revision. The registry measured 188.935 MB on
30 November. Monitor Cloud Build minutes, image storage and retention,
Cloud Logging volume, Secret Manager versions and accesses, cross-cloud egress,
and Neon compute, storage, and transfer quotas. Retain the images needed for
rollback. Free allowances are shared or plan-dependent, and account-wide charges
were not verified. [Google Cloud free allowances](https://docs.cloud.google.com/free/docs/free-cloud-features)
