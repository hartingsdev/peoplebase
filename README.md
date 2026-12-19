# Kontakte

Kleine Kontaktverwaltung für eine Person: Kontakte, Geburtstage, Beziehungen und woher man sich kennt. Kontakte pflegst du am Handy (DAVx5) oder in eM Client, Beziehungen und Notizen im Browser, und eine KI kann alles davon.

Was sie können soll und wie sie aufgebaut ist, steht in [docs/anforderungen-und-plan.md](docs/anforderungen-und-plan.md). Die Probe mit den echten Apps steht in [docs/geraeteprobe.md](docs/geraeteprobe.md).

## Entwickeln

```sh
uv sync
uv run pytest
uv run ruff check . && uv run ruff format --check .
```

Die Tests starten die ganze Anwendung samt Anmeldedienst auf diesem Rechner und benutzen nur erfundene Kontakte.

## Betreiben

Ein Container, ein Datenordner (`/data`), Port 8000, davor ein Reverse-Proxy mit HTTPS. Die Anwendung schützt alle Wege selbst. Eine zusätzliche Anmeldung im Proxy würde den Abgleich und die KI aussperren.

| Variable | Bedeutung |
|---|---|
| `ORIGIN` | Öffentliche Adresse, zum Beispiel `https://kontakte.example.org` |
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
| eM Client, DAVx5 | `<ORIGIN>/dav/` | Benutzer `ich`, App-Passwort aus „Zugänge“ |
| Claude | `<ORIGIN>/mcp` | OAuth mit Client-ID und Geheimnis |
| Andere KI-Programme | `<ORIGIN>/mcp` | API-Schlüssel als Bearer-Token |
| Skripte | `<ORIGIN>/export` | API-Schlüssel als Bearer-Token |

### Sichern

Alles liegt im Datenordner: die vCards unter `radicale/`, der Rest in `kontakte.sqlite`. Halte den Dienst für eine Dateisicherung kurz an. Ein Export enthält alle Kontakte, Zusatzangaben und Beziehungen, aber weder Verlauf noch Zugänge.

## Aus Monica übernehmen

Nötig ist eine Sicherung der Datenbank mit `mysqldump`. Der SQL-Export aus Monicas Oberfläche reicht nicht: Ihm fehlen die Labels und der Papierkorb-Vermerk.

```sh
kontakte monica monica.sql --fotos storage/app/public
```

Das ist ein Probelauf. Er nennt die Zahlen und alles, was nicht übernommen wird. Mit `--schreiben` wird übernommen und zur Kontrolle neu eingelesen. Nimm dafür einen leeren Datenordner und starte den Dienst erst danach. Bricht die Übernahme ab, lösche den Ordner und beginne neu.
