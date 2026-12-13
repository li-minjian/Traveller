# Traveller Landing und Astryx

Stand: erster Implementierungsschritt zu #178 und #179. Ausgangspunkt ist die integrierte Workspace-Version aus #176. Login, User Service, My Trips und Settings folgen mit #180–#185; hier gibt es keine scheinbar funktionierenden Account-Aktionen.

## Technik

- Astryx Core und Neutral Theme 0.7.20 sowie StyleX 0.19.2 sind exakt gepinnt. React, Vite und Tailwind bleiben bestehen. Die Bibliothek steht unter der MIT-Lizenz ([Upstream](https://github.com/meta/astryx)).
- Der Landing-Route werden die vorkompilierten Astryx-Komponenten per Lazy Import geladen. Die vorhandenen Tailwind-Tokens bleiben für das Seitenlayout maßgeblich; die Astryx-Basis- und Theme-Layer liegen vor Komponenten und Utilities. Kein zusätzlicher globaler Reset und keine neue Build-Plugin-Konfiguration. Der Theme-Provider gilt für die Landing Page. Eine Wiederverwendung für Settings ist vorgesehen.
- Die Route `/` ist die Landing Page; `/chat` und `/status` bleiben erreichbar. Gäste brauchen kein Konto. Die Beispiele füllen nur den Eingabetext.
- Die Landing Page übergibt den Entwurf über den Router an den vorhandenen Chat-Composer; sie sendet keine Nachricht und erzeugt keine eigene Session. Der Nutzer sendet bewusst im Chat. Der Chat übernimmt weiterhin das bestehende Session-Verhalten. Der einmalige Router-State wird nach der Übernahme entfernt; ein noch nicht gesendeter Entwurf ist flüchtig. Neue Session-/Persistenzanforderungen und genau-einmalige automatisierte Übergabe bleiben in #74 abzustimmen. Keine zweite API-Schicht.
- Demo-/Real-Trennung und Backend/Planner-Verträge bleiben unverändert.

## Prüfung

```bash
cd frontend
npm ci
npm run typecheck
npm run lint
npm test
npm run build
npm run build:demo
```

Die Tests prüfen leere Eingabe, Beispielauswahl, Gastnavigation, Entwurfsübergabe und bewusstes Absenden im vorhandenen Chat. Browser-Abnahme (Desktop/Mobile, Fokus, CSS-Kaskade und Farbkontrast) sowie das GitHub Quality Gate sind zusätzlich vor dem Merge zu prüfen. Account-Funktionen und Agent-Personalisierung sind nicht Bestandteil dieses Schritts. Die Beta-Version von Astryx bleibt ein bewusst begrenzter technischer Einsatz; bei Regressionen kann die Integration unabhängig vom Workspace zurückgenommen werden.

## Astryx-Kompatibilität

Astryx Core und Neutral Theme 0.7.20 verwenden React 19 und vorkompiliertes
StyleX-CSS. Der Landing-Import lädt Komponenten und Styles zusammen. Tailwind
behält seine eigene Preflight-Schicht. Neutral Theme begrenzt seine
Elementregeln auf `data-astryx-theme`. Der reguläre App-Einstieg lädt das
Astryx-Stylesheet erst beim Besuch der Landing Page.

| Funktion | Geprüfter Einstieg / Integrationsgrenze |
| --- | --- |
| Aktion | `Button` mit `label`, `type`, `isDisabled` und optional `isLoading`. Astryx implementiert `aria-disabled`; ein Formular prüft seinen Entwurf auch im Submit-Handler. |
| Composer | `TextArea` mit kontrolliertem Text, `htmlMaxLength` und Ref auf das Eingabefeld. Beispiel und Tastaturfokus wurden gemeinsam geprüft. |
| Eingabe / Dezimalwert | `TextInput` mit `status` für Fehlermeldungen. `NumberInput` verarbeitet JavaScript-Zahlen; für exakte Dezimaleingaben ist ein validierter String im `TextInput` die vorgesehene Option. |
| Auswahl | `Selector` mit typisierten Optionen; `CheckboxInput` und `Switch` mit booleschem Zustand. `RadioList` mit `RadioListItem` ist in den Typdeklarationen vorhanden und bleibt für Settings im Browser zu prüfen. |
| Dialog / Feedback | `Dialog` mit `isOpen`/`onOpenChange` und `DialogHeader`; Escape und Rückkehr des Fokus wurden im separaten Formular geprüft. Dauerhafte Speicherzustände brauchen eine eigene sichtbare Statusmeldung. |

Die neutralen Komponenten eignen sich für den begrenzten lokalen Einsatz.
Die Vite-Warnungen zu großen Chunks und Direktiven des Herstellers bleiben
beobachtbar. Settings, Kontrast und finale Design-Abnahme haben eigene
Prüfkriterien.

## Landing R2

`/` zeigt Hero mit Composer, Einstieg und Reiseideen, anschließend
Funktionsübersicht, Workspace-Vorschau, Abschlussaktion und Footer. Die
Originalillustrationen aus R2 liegen als SVG-Sprite beim Landing-Code.
Die Vorschau kennzeichnet die Beispieldaten als Illustration. Ideen und
Beispiele befüllen den Composer und geben ihm den Fokus zurück. Sign-in
bleibt bis zur Integration aus #180 deaktiviert. Der Gastzugang und der
Status-Link verwenden die bestehenden Routen.

Die Seite verwendet die bereits geladene Inter Variable. Bei 621–950 px
und ab 1550 px begrenzt sie die Überschrift geringfügig, damit die
zweiteilige Setzung mit dieser Schrift in den vorgesehenen Ausschnitt
passt. Weiß auf den Illustrationen erhält einen dunkleren Verlauf.
