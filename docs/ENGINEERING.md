# Engineering-Leitfaden

## Vom Issue zum Merge

1. Arbeit im Issue abgrenzen. Aufwand in Stunden schätzen und Ist-Zeit separat führen. Als Teil des Wochenbudgets von 10 Stunden pro Person planen.
2. Vom aktuellen `main` abzweigen. Verwende `feature/<thema>`, `fix/<thema>` oder `docs/<thema>`. Die Branches `main` und `feature/cloud-run-deployment` sind Integrationsziele.
3. PR mit `Closes #…` oder `Refs #…` bei Teillieferungen eröffnen. Änderungen, Prüfnachweis sowie Auswirkungen auf Datenbank, Konfiguration und API angeben.
4. Peer-Review ist empfohlen. Autor:innen beantworten vorhandene Kommentare und klären offene Gespräche vor dem Merge. Die Freigabe eines Teammitglieds ist optional.
5. Bei grünem **Quality Gate** auf aktueller Basis und aufgelösten Gesprächen manuell per **Squash and merge** integrieren. PR-Titel und Ticketbezug im Squash-Commit erhalten. Releases nach Shared DEV in einem separaten PR gegen den DEV-Branch prüfen.

## CI und Migrationen

Der stabile Pflichtcheck ist der Job **Quality Gate** aus **Traveller CI** (GitHub Actions). Er läuft für jeden PR und für jeden Push auf einen Integrationsbranch. Reine Markdown-Änderungen unter `docs/` oder in `README.md` dürfen nur bei erfolgreicher Pfadprüfung beide Prüfjobs überspringen. Änderungen an Vertragsbeispielen, Workflows und unbekannten Pfaden sowie jeder Release-Push führen die volle Suite aus. Fehler, Abbrüche und unerwartet übersprungene Jobs blockieren das Gate.

| Job | Prüfungen |
| --- | --- |
| Frontend | Node 24, Typen, ESLint, Vitest, regulärer Build und beide Demo-Build-Wege mit Worker-Prüfungen |
| PostgreSQL, Planner and container integration | Compose-Images und Frontend-Produktionsimage, PostgreSQL-Startmigration, Modellabgleich, Django-Tests in eigener Testdatenbank, Planner- und Vertragstests, HTTP-Durchstich mit dem echten Dummy-Planner |

Lokal in einem separaten Checkout mit Compose (Version 2.24.4 oder neuer):

```bash
cp .env.example .env
export COMPOSE_PROJECT_NAME=traveller-ci-local
docker compose -f compose.yaml -f ci/compose.yaml up --build --wait
docker build --target production -t traveller-ci-local-frontend:production frontend
docker compose exec -T backend python manage.py makemigrations --check --dry-run
docker compose exec -T backend python manage.py migrate --check
docker compose exec -T backend python manage.py test --noinput
docker compose exec -T journey-planner python -m pip install --user jsonschema==4.26.0 PyYAML==6.0.3
docker compose exec -T journey-planner python manage.py test --noinput
docker compose exec -T backend python - < ci/stack-smoke.py
docker compose -f compose.yaml -f ci/compose.yaml down --volumes
```

Der CI-Stack verwendet lokale Beispieldaten, eine eigene PostgreSQL-Instanz, keine freigegebenen Host-Ports und Offline-Provider. Bei einem Fehler den betroffenen Job öffnen, den Schritt und gegebenenfalls die Compose-Logs prüfen. Bei Abbruch den Lauf wiederholen. Adressiere bei Modelländerungen bestehende Datensätze im PR. Prüfe Datenmigrationen zusätzlich auf einem repräsentativen, bereinigten Datenstand. Plane Schemaänderungen so, dass alte und neue Revisionen während des Rollouts und beim App-Rollback funktionieren. Destruktive Änderungen und irreversible Backfills separat koordinieren.

## Empfohlene GitHub-Regeln

Für `main` und den DEV-Integrationsbranch nach dem Pilot dieselben Regeln branchgenau einrichten. PR erforderlich, null Pflichtfreigaben, aufgelöste Gespräche, aktueller Stand zur Basis, **Quality Gate** von GitHub Actions, lineare Historie, keine Force-Pushes oder Branch-Löschungen und keine Admin-Umgehung. Alle drei Merge-Methoden sind derzeit repo-weit verfügbar. Squash zunächst als Teamkonvention nutzen.

Traveller ist öffentlich und Actions sind aktiv. GitHub stellt Branch-Rulesets und Deployment-Environments für öffentliche Repositorys bereit. Die API legte den Tarif des persönlichen Kontos bei der Prüfung nicht offen. Die konkrete Schutzkonfiguration wird auf `ci/protection-test` geprüft. Nach dem Pilot gilt dasselbe Ruleset exakt für `main` und den DEV-Integrationsbranch. [Branch Protection](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-protected-branches/about-protected-branches) · [Environment-Schutz](https://docs.github.com/en/actions/how-tos/deploy/configure-and-manage-deployments/manage-environments)

## Shared DEV und Rollback

Der freigegebene Betrieb nutzt weiterhin einen manuellen, SHA-gepinnten regionalen Cloud Build. Ablauf, Betriebsdaten und der offene Trigger-403 stehen in [PR #150 und dessen Shared-DEV-Anleitung](https://github.com/li-minjian/Traveller/pull/150). CI und Merge-Standard sind davon unabhängig. Der Actions-Entwurf braucht `cloudbuild.yaml`, `deploy/cloud-run-dev.sh` und die privaten HTTP-Endpunkte aus dem geprüften Deployment-Stand sowie die CI- und Deployment-Workflows auf dem DEV-Branch. Die manuelle Auswahl eines Workflows setzt voraus, dass die Datei zugleich auf dem Default-Branch registriert ist. Ein Merge nach `main` kann bestehende Vercel- und Cloud-Build-Integrationen auslösen. Vor dem Merge mit den Projektverantwortlichen abstimmen. [GitHub-Ereignisse](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#workflow_dispatch)

Die [Pilot-Anleitung](CD_PILOT.md) enthält die konkreten GitHub- und IAM-Einstellungen, die sichere Merge-Reihenfolge sowie die Prüfungen und Freigaben für den ersten Lauf.

### Freigabepunkte des Actions-Piloten

- Vor Änderungen an IAM, Cloud-Ressourcen oder automatischer Ausführung Projektfreigabe einholen. Zuerst den DEV-Branch schützen und `shared-dev` auf genau diesen Branch beschränken. Das Environment arbeitet ohne Pflichtreviewer. `DEV_DEPLOY_ENABLED` für den Live-Pilot erst nach Freigabe des exakten SHA auf `true` setzen. Workflow und Skripte auf dem DEV-Branch genauso prüfen wie Anwendungscode.
- Eine getrennte GitHub-WIF-Vertrauensbeziehung vorsehen. Zulässig sind ausschließlich Repository-ID `1418649544`, Owner-ID `211904136`, Ref `refs/heads/feature/cloud-run-deployment`, Ereignis `workflow_dispatch`, Environment `shared-dev` und `workflow_ref` gleich `li-minjian/Traveller/.github/workflows/deploy-shared-dev.yml@refs/heads/feature/cloud-run-deployment`. Die Principal-Bindungen auf die beiden vorgesehenen Service Accounts und den dedizierten Pool beschränken. [Google WIF](https://docs.cloud.google.com/iam/docs/workload-identity-federation-with-deployment-pipelines)
- Der Submitter braucht für den Pilot `cloudbuild.builds.create`, `cloudbuild.builds.get` und `iam.serviceAccounts.actAs` ausschließlich auf dem vorhandenen `traveller-ci`-Konto, wobei die beiden Cloud-Build-Rechte auf Projektebene liegen. IAM für Registry, Migration und Dienste bleibt beim vorhandenen Build-Executor. Vor Freigabe prüfen, dass die Projektrichtlinien und Bindungen das Ausweichen auf Default-, Legacy- oder andere Build-Konten verwehren. Breite Build-Erstellung ist ein Freigaberisiko. Der getrennte Smoke-Account braucht nur Invoker auf dem privaten Django-Dienst. Django erreicht den Planner über seine bestehende Laufzeitidentität. Für beide Konten nur die erforderliche föderierte Impersonation einrichten. Kein Service-Account-Schlüssel. [Cloud Build mit eigener Service Identity](https://docs.cloud.google.com/build/docs/securing-builds/configure-user-specified-service-accounts)
- Environment-Variablen aus genehmigter DEV-Konfiguration setzen. `DEV_WIF_PROVIDER`, `DEV_SUBMITTER_ACCOUNT` und `DEV_SMOKE_ACCOUNT` bestimmen die Identitäten. `DEV_PROJECT_ID`, `DEV_REGION`, `DEV_SOURCE_LINK` und `DEV_BUILD_EXECUTION_ACCOUNT` (E-Mail) wählen das vorhandene regionale Build-Ziel. `DEV_DB_HOST`, `DEV_MIGRATION_DB_HOST`, `DEV_DB_USER`, `DEV_DB_NAME` und `DEV_BACKEND_HOST` sind die bestehenden unkritischen Laufzeitwerte. `DEV_BACKEND_URL` ist die private Tagged-URL, `DEV_BACKEND_AUDIENCE` die kanonische Cloud-Run-URL. Die Secret-Versionen bleiben im Build gepinnt. Zugangsdaten und private Einladungslinks bleiben außerhalb des Repos und der Logs.
- Vor Freigabe bekannte gute Backend- und Planner-Revisionen sowie die Migrationskompatibilität festhalten. Den Workflow manuell auf dem DEV-Branch mit dem vollständigen geprüften SHA starten. Er verlangt einen erfolgreichen Push-CI-Lauf samt Gate für genau diesen SHA, Branch-Schutz und die exakte Environment-Branchregel. Der vorhandene Build rollt erst nach erfolgreicher Migration am direkten PostgreSQL-Endpunkt aus. Der Smoke prüft den privaten Backend-Tag mit Kurzzeit-Token, Datenbankverbindung und die vom Planner gelieferten Orte. Die geschützte Vercel Preview anschließend mit einem Team-Login prüfen.
- Alle automatisierten Läufe teilen sich eine Concurrency-Gruppe und warten auf den Build. Manuelle Einreichungen und Rollbacks mit dem Team koordinieren. Bei Abbruch oder Timeout kann der Cloud Build weiterlaufen. Build-ID aus der Actions-Zusammenfassung prüfen und einen terminalen Status abwarten, bevor ein neuer Release oder Rollback startet. Bei einer fehlenden ID die regionalen Builds zur Startzeit abgleichen. Einen laufenden Migrationsjob auslaufen lassen. CI-Lauf, Actions-Release, Git-SHA, Build-ID, Image-Digests, Ausführung der Migration, Cloud-Run-Revisionen und Smoke-Ergebnisse im Release-Issue vermerken.
- Bei Fehler nach dem Rollout die bekannte gute Backend-Revision auf den Tag `shared-dev` zurücksetzen und bei Bedarf den Planner-Traffic auf dessen bekannte gute Revision legen. Die Befehle stehen in der Shared-DEV-Anleitung. Ein App-Rollback setzt das Schema nicht zurück. Bei inkompatiblem Schema mit den Projektverantwortlichen Datenwiederherstellung oder Vorwärtskorrektur abstimmen. Smoke erneut prüfen und Rückrollnachweis sichern.
- Vor Umstellung einen autorisierten positiven Lauf samt Smoke und Rollback dokumentieren. Fehlende Freigabe, ungeschützter Branch, abweichender SHA, fehlendes oder fehlgeschlagenes CI, Fremdrepos und unerlaubte Workflow-Identitäten und Build-Konten müssen blockiert sein. Der manuelle WIF-Lauf samt Rollback und der [erste automatische Lauf](https://github.com/li-minjian/Traveller/actions/runs/46444436132/attempts/2) sind verifiziert.

### Synchronisierung und automatischer DEV-Rollout

`bash ci/prepare-dev-sync.sh` bereitet nach erfolgreicher Push-CI einen normalen PR vor, der den exakten Baum von `main` in den geschützten DEV-Branch übernimmt. Ein bestehender Sync-PR bündelt Änderungen. Bei Abweichungen zuerst prüfen und abgleichen. Nach dem Sync-Merge startet das Deployment automatisch hinter dem Quality Gate des exakten DEV-Commits. Fehler stehen im Actions-Lauf und Cloud-Build-Nachweis. Ein abgebrochener oder fehlgeschlagener Deploy lässt die Release-Sperre bis zur Klärung bestehen. [Aktivierung und Wiederherstellung](CD_PILOT.md#permanent-activation-candidate)
