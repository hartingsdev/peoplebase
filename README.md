# Peoplebase

Kleine Kontaktverwaltung für eine Person: Kontakte, Geburtstage, Beziehungen und woher man sich kennt. Kontakte pflegst du am Handy (DAVx5) in eM Client oder im Browser, Beziehungen im Browser, und eine KI kann alles davon.

Was sie können soll und wie sie aufgebaut ist, steht in [docs/anforderungen-und-plan.md](docs/anforderungen-und-plan.md). Die Probe mit den echten Apps steht in [docs/geraeteprobe.md](docs/geraeteprobe.md).

## Entwickeln

```sh
uv sync
uv run pytest
uv run ruff check . && uv run ruff format --check .
```

Die Tests starten die ganze Anwendung samt Anmeldedienst auf diesem Rechner und benutzen nur erfundene Kontakte.

### Ansehen

```sh
uv run python scripts/vorschau.py
```

Startet <http://localhost:8000> mit erfundenen Kontakten und einem Test-Anmeldedienst, der jeden hineinlässt. Nur auf diesem Rechner erreichbar. `--sprache de` stellt die Vorschau auf Deutsch um, `--sprache en` auf Englisch.

### Sprachen

Es gibt eine Sprache für die ganze Installation. Vorgabe ist Englisch, umgestellt wird sie auf der Seite „Geräte und KI“. Die englischen Texte stehen im Code und in den Vorlagen als `t("…")` oder `q("…")`, jede weitere Sprache ist eine Datei in `src/peoplebase/sprachen`.

Eine neue Sprache: `de.json` kopieren, zum Beispiel als `fr.json`, und die rechten Seiten übersetzen. Unter `English` steht, wie die Sprache sich selbst nennt. Mehr ist nicht nötig, der Umschalter zeigt sie dann an. `uv run pytest tests/test_sprache.py` meldet fehlende, überflüssige und falsch übersetzte Platzhalter.

## Betreiben

Ein Container, ein Datenordner (`/data`), Port 8000, davor ein Reverse-Proxy mit HTTPS. Die Anwendung schützt alle Wege selbst. Eine zusätzliche Anmeldung im Proxy würde den Abgleich und die KI aussperren.

| Variable | Bedeutung |
|---|---|
| `ORIGIN` | Öffentliche Adresse, zum Beispiel `https://peoplebase.example.org` |
| `OIDC_ISSUER` | Aussteller, genau wie im Discovery-Dokument, samt Schrägstrich am Ende |
| `OIDC_CLIENT_ID`, `OIDC_CLIENT_SECRET` | Vertraulicher Client beim Anmeldedienst |
| `OIDC_NUTZER` | Kennung (`sub`) des einen Kontos mit Zugang. Fehlt sie, kommt niemand hinein. |
| `DATEN` | Datenordner, im Container `/data` |

Die eigene Kennung erfährst du so: ohne `OIDC_NUTZER` starten und dich anmelden. Die Seite lehnt ab und nennt sie.

Im Anmeldedienst (Authentik) braucht der Client:

- Rückkehradressen `<ORIGIN>/anmelden/zurueck` und für Claude `https://claude.ai/api/mcp/auth_callback`
- einen RSA-Schlüssel zum Signieren und die Scopes `openid`, `profile`, `offline_access`

### Zugänge

| Wer | Adresse | Anmeldung |
|---|---|---|
| Browser | `<ORIGIN>` | OAuth |
| eM Client, DAVx5 | `<ORIGIN>/dav/` | Benutzer `ich`, App-Passwort aus „Geräte und KI“ |
| Claude | `<ORIGIN>/mcp` | OAuth mit Client-ID und Geheimnis |
| Andere KI-Programme | `<ORIGIN>/mcp` | API-Schlüssel als Bearer-Token |
| Skripte | `<ORIGIN>/export` | API-Schlüssel als Bearer-Token |

### Sichern

Alles liegt im Datenordner: die vCards unter `radicale/`, der Rest in `peoplebase.sqlite`. Halte den Dienst für eine Dateisicherung kurz an. Ein Export enthält alle Kontakte, Zusatzangaben und Beziehungen, aber weder Verlauf noch Zugänge.
