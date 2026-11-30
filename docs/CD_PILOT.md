# Shared DEV Actions pilot

Use this runbook with the [engineering guide](ENGINEERING.md) and [the pinned-build operating instructions](https://github.com/li-minjian/Traveller/pull/150). Cloud Build remains the build executor and performs the existing migration and rollout. The Actions job submits the same reviewed Git SHA through Developer Connect. Record approvals, Actions runs, Cloud Build IDs, migration execution names, revision names, and image digests in #146 and #148. Keep access tokens, database credentials, and guest links out of issues and summaries.

## Baseline and applied safeguards (30 November 2026)

- The default branch is `main` at `66c5ad8`. `feature/cloud-run-deployment` serves `b665800`. The deployment workflow becomes dispatchable after #155 reaches the default branch. The protection pilot uses `ci/protection-test` and binds `Quality Gate` to GitHub Actions app 15368.
- The tagged Django revision is `traveller-git-00006-nik`. Default Django traffic remains on `traveller-git-00002-nb7`. The Planner serves `traveller-journey-planner-00003-hdk`. Both DEV services record build `ce248cc4-499d-4458-9ccc-8ff88c6bb1f7`. Migration `traveller-migrate-x69m5` succeeded.
- The regional trigger `f3104fff-f432-4787-a45e-a57f8c629f3c` has been disabled in place, matches pushes to `main`, and uses the Compute Engine default account. Its inline deployment lacks the DEV traffic controls. Cloud Build reports the same Compute account as the regional default. The existing `traveller-vercel` WIF pool belongs to runtime traffic. Required Cloud APIs are already enabled.
- Vercel Production tracks `main`, auto-assigns domains, exposes system variables, and has a temporary Ignored Build Step for production builds from `main`. The public demo points to `dpl_2KNE2N8zY5f5QrEEvBJbCTofbcd`. The project’s GitHub notification settings control callbacks and must not be treated as a production build freeze.

## Merge and protection sequence

1. Have the repository owner authorize a merge window before any changes below. Snapshot the full legacy trigger configuration privately and record the Vercel production deployment ID and existing Ignored Build Step. Wait for any active build or deployment to finish.
2. Disable **only** the legacy trigger using the regional Cloud Build trigger PATCH with `updateMask=disabled` and the saved full trigger definition with its `disabled` field set to true. GET the trigger separately and require `disabled=true`. A failed verification blocks the main merges. Preserve Developer Connect and the pinned-build runtime identities. [Cloud Build PATCH](https://docs.cloud.google.com/build/docs/api/reference/rest/v1/projects.locations.triggers/patch)
3. Set the existing Vercel project's Ignored Build Step (`commandForIgnoringBuildStep`) to the expression below during the window. Exit zero skips a build. Verify the saved command and the public deployment ID before either merge. The protected Preview branch should continue using its existing Vercel integration. [Vercel Ignored Build Step](https://vercel.com/kb/guide/how-do-i-use-the-ignored-build-step-field-on-vercel)

   ```sh
   if [ "$VERCEL_ENV" = production ] && [ "$VERCEL_GIT_COMMIT_REF" = main ]; then exit 0; fi; exit 1
   ```

4. Pilot [the exact-ref ruleset](../ci/branch-protection.json) on `ci/protection-test` before activating it on `main` and DEV. Verify a green PR with no reviews is mergeable and an administrator direct push is rejected. The active ruleset requires PRs, resolved review conversations, strict `Quality Gate` from app 15368, and linear history. Its bypass list is empty, and deletion and force-push are blocked. Peer review is encouraged.

   ```bash
   gh api -X POST repos/li-minjian/Traveller/rulesets --input ci/branch-protection.json
   ```
5. A human squash-merges #155 first, waits for `Traveller CI` on the new `main`, and verifies that Actions registers `deploy-shared-dev.yml`. Next, update the #150 review branch against `main` through the existing PR and let the new CI check it. A human squash-merges #150 after its green gate. The two trees merge cleanly. No root Dockerfile is involved. #150 contains frontend files used by Vercel, so the freeze applies to both merges. Confirm no legacy-trigger build ran and the production deployment ID stayed fixed after each merge. Keep the legacy trigger disabled until its blast radius is reviewed. Restore the Vercel ignore setting only when the merge window is closed, all events are settled, and the owner authorizes normal future production pushes.
6. Open a synchronization PR targeting `feature/cloud-run-deployment` whose tree matches the combined result from the two merged PRs. Compare the candidate's backend, migrations, planner, frontend and pinned-build files to the running `b665800` baseline before handing the PR to the operator for merge. The clean combination of #150 and the initial #155 matched those paths, so the first pilot can exercise unchanged runtime code. Use the DEV branch's actual post-merge SHA and rerun this tree comparison and full push CI. Never use a PR merge ref. [GitHub manual dispatch requirements](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#workflow_dispatch)

## Configure a one-SHA pilot after approval

GitHub environment `shared-dev` uses [the environment payload](../ci/shared-dev-environment.json), zero required reviewers, and a single custom branch policy with type `branch` and name `feature/cloud-run-deployment`. Read the environment and the selected branch policy back. Keep `DEV_DEPLOY_ENABLED=false` until the exact SHA is approved for the live pilot. Branch protection and the CI preflight also enforce the trusted ref. [Environment controls](https://docs.github.com/en/actions/how-tos/deploy/configure-and-manage-deployments/manage-environments)

Prepare these Google resources in project `bpvs-traveler` only after IAM approval:

| Resource | Scope |
| --- | --- |
| Global pool with disabled provider `traveller-github-dev/github` | GitHub issuer `https://token.actions.githubusercontent.com`, provider's canonical audience, `google.subject=assertion.repository_owner_id + ':' + assertion.repository_id + ':' + assertion.environment`, and the condition below. Enable the provider only in the approved release window. |
| `traveller-gh-submit@bpvs-traveler.iam.gserviceaccount.com` | Dedicated keyless account. Give the one subject below `roles/iam.workloadIdentityUser` on this account only. |
| Project custom role `travellerGithubBuildSubmit` | Exactly `cloudbuild.builds.create,cloudbuild.builds.get`. Bind to the submitter with a UTC `request.time < timestamp("…")` condition covering the approved window. Act-as (`roles/iam.serviceAccountUser`) is scoped to `traveller-ci` only. |
| `traveller-gh-smoke@bpvs-traveler.iam.gserviceaccount.com` | Dedicated keyless account. Grant the one subject below `roles/iam.serviceAccountOpenIdTokenCreator` on this account and grant the account `roles/run.invoker` on `traveller-git` only. |
| Existing accounts and services | Build Executor `traveller-ci` continues to use its existing permissions. Preserve backend, Planner, registry, Developer Connect, Secret Manager versions, database, and the Vercel provider. |

Substitute the full CI-verified protected branch tip for `REVIEWED_SHA` in this CEL condition. Bind both account policies to the single repo/environment subject `principal://iam.googleapis.com/projects/95404614849/locations/global/workloadIdentityPools/traveller-github-dev/subject/211904136:1418649544:shared-dev`.

```text
assertion.repository_id == '1418649544' &&
assertion.repository_owner_id == '211904136' &&
assertion.ref == 'refs/heads/feature/cloud-run-deployment' &&
assertion.ref_type == 'branch' &&
(assertion.ref_protected == 'true' || assertion.ref_protected == true) &&
assertion.environment == 'shared-dev' &&
assertion.event_name == 'workflow_dispatch' &&
assertion.workflow_ref == 'li-minjian/Traveller/.github/workflows/deploy-shared-dev.yml@refs/heads/feature/cloud-run-deployment' &&
assertion.sha == 'REVIEWED_SHA' &&
assertion.workflow_sha == 'REVIEWED_SHA'
```

The issuer advertises every claim above. The mapped subject uses immutable repository and owner IDs and is independent of GitHub's default subject layout. Verify federation with the identity-only dispatch before granting project build permissions. Keep raw tokens out of logs. Verify effective act-as is allowed on `traveller-ci` and denied on the Compute default and other identities. Cloud Build uses its project-level create permission for multiple operations, including trigger administration. The one-SHA provider, expiring project-role binding and scoped act-as constrain this pilot. Investigate any unexpected effective access before proceeding. [Google WIF](https://docs.cloud.google.com/iam/docs/workload-identity-federation-with-deployment-pipelines) · [GitHub OIDC claims](https://docs.github.com/en/actions/reference/security/oidc) · [Cloud Build execution accounts](https://docs.cloud.google.com/build/docs/securing-builds/configure-user-specified-service-accounts)

Set the environment variables listed in [the engineering guide](ENGINEERING.md). Use the existing `europe-west1` Developer Connect link, `traveller-ci` executor, tagged Django URL, and the canonical Django service URL as ID-token audience. Derive the pooled database hostname from serving Django and its direct counterpart from the existing migration job configuration. Keep the password in Secret Manager. Verify the pinned secret versions against both current deployments before dispatch.

## Verify deployment and rollback

- With provider disabled and `DEV_DEPLOY_ENABLED=false`, dispatch the new workflow on `main` and confirm it rejects the ref. Dispatch on DEV with a malformed SHA and with a well-formed mismatched SHA. The preflight must reject them before the environment or credentialed job. The CI fixture tests also verify a failed run, failed latest gate, missing and pending CI, and cancellation through the unsuccessful CI conclusion. Keep the approved DEV ref available for a successful push check.
- After approval to provision identities, enable the one-SHA provider while keeping `DEV_DEPLOY_ENABLED=false`. Dispatch with `deploy=false` (the default) on the CI-verified DEV SHA. The submitter obtains a short-lived Google access token and the smoke identity runs read-only checks against the currently serving DEV tag. This tests federation and both service-account bindings before granting the project build role or act-as on the executor.
- After explicit approval for the exact release SHA and rollback window, record the previous backend tag, default Django traffic, Planner revision, most recent migration and active build list. Enable the one-SHA provider and environment flag. Dispatch with `gh workflow run deploy-shared-dev.yml --ref feature/cloud-run-deployment -f commit_sha="$approved_sha" -F deploy=true`. Check that OIDC uses the submitter and smoke identities. The workflow verifies `source.developerConnectConfig.revision`, the link, `COMMIT_SHA`, the executor, and the absence of a trigger ID on the Cloud Build record. The verified baseline left `sourceProvenance` empty, so use the recorded Developer Connect source fields for this check.
- Confirm the migration execution completed successfully before the rollout, both ready revisions use the new build ID and image digests, and default Django traffic still points to the pre-pilot revision. Verify the private Django health and Planner smokes in Actions and use an authenticated teammate session to check the protected Vercel Preview. Confirm public Vercel deployment and legacy trigger state after the pilot. End the authorization window by disabling the provider and setting `DEV_DEPLOY_ENABLED=false`.
- For the approved rollback rehearsal, restore the previous Planner traffic and the previous Django `shared-dev` tag using the existing rollback commands from #150. Check both traffic assignments and repeat the protected smoke. Record the resulting known-good state. Leave the database schema in place. A migration that is incompatible with the old revisions blocks this rehearsal and requires a separate recovery decision. Keep the verified pinned-build path available.

## Automatic execution assessment

Keep the pilot on manual dispatch. After a successful manual deployment and rollback, the same workflow can be made reusable and called from `Traveller CI` after `Quality Gate` on protected DEV pushes. Gate on the reviewed push event, exact repository/ref, exact current SHA and the successful gate in that same run. The current CI run is still in progress when the downstream job starts, so this change needs its own verifier and tests. The reusable call preserves the DEV ref for environment checks and needs a separately approved OIDC claim policy for the exact caller and reusable workflow. A `workflow_run` listener uses the default branch's ref by default, which conflicts with the current DEV-only environment and provider. Keep the exact environment branch restriction and the same concurrency group. Enable persistent execution after the successful manual pilot and approval of the automation's trust policy. [GitHub workflow events](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#workflow_run)
