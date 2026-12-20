# Peoplebase: Anforderungen und Plan

Stand: 19.12.2026. Eigene, kleine Kontaktverwaltung als Ersatz für Monica.

## Wozu

Kontakte entstehen dort, wo man gerade ist, oft am Handy. Am Desktop pflegt man nach, was in kein Adressbuch passt: wer zu wem gehört und woher man jemanden kennt. Eine KI soll dieselben Daten ansehen, nutzen und pflegen können.

## Vom Nutzer entschieden

- Möglichst kleines, flexibles, erweiterbares MVP. Nur der Kern.
- Keine Erinnerungen in der ersten Version (Entscheidung vom 19.12.2026; vorher eine Muss-Anforderung).
- Technik nach Eignung, nicht nach anderen Projekten. Selbst bauen ist erlaubt, wo es besser passt als Zurechtbiegen.
- Keine Übernahme aus Monica als Teil der Software (Entscheidung vom 19.12.2026; vorher eine Muss-Anforderung).
- Alles an einem Kontakt lässt sich auch im Browser bearbeiten (19.12.2026).
- Drei Ansichten (20.12.2026): **Heute** als Startseite, **Menschen** als Arbeitsplatz und Grundlage, **Netz** für die Beziehungen. Entwürfe dazu in `docs/entwuerfe`.
- KI-Zugriff ist Teil des Kerns. Anmeldung mit OAuth, dazu App-Passwörter und API-Schlüssel.
- Testgetriebene Entwicklung.
- Mehrsprachig mit Englisch als erster Wahl, Deutsch als zweiter (20.12.2026).

## Muss

1. Kontakte mit Vor- und Nachname, mehreren Telefonnummern, E-Mails und Adressen, jeweils mit Label.
2. Beziehungen, von beiden Seiten richtig sichtbar.
3. Geburtstage, auch ohne Jahr und am 29. Februar.
4. Abgleich in beide Richtungen mit eM Client und DAVx5.
5. Geburtstagskalender in beiden Apps, nur lesend.
6. Export aller Daten in offenem Format.
7. KI kann suchen, lesen, anlegen, ändern und Beziehungen pflegen.

Dazu: „Woher kenne ich die Person“ mit Datum, Ort und über wen, Notiz, Geschlecht, verstorben mit Todestag, Essen, weitere Kontaktwege (Website, Signal und andere). Mehrfach je Person: Notizen mit Datum, Ereignisse, Geschenkideen, Haustiere, Links (zum Beispiel zu Immich). Wunsch des Nutzers vom 20.12.2026.

## Nicht in dieser Version

Erinnerungen, mehrere Benutzer, alles Weitere aus Monica.

## Aufbau (Entscheidungen des Entwicklers)

Ein Python-Dienst, ein Datenordner.

| Teil | Aufgabe |
|---|---|
| Radicale, eingebettet | Spricht CardDAV/CalDAV und speichert die vCards. Einzige Quelle für Kontaktdaten. |
| `dav.py` | Prüft App-Passwörter, protokolliert jede Änderung, gleicht den Geburtstagskalender ab. |
| `vcard.py` | Liest und ändert vCards, ohne unbekannte Felder anzutasten. |
| `store.py` (SQLite) | Beziehungen, Zusatzangaben, Verlauf, Schlüssel. |
| `eintraege.py`, `daten.py` | Arten von Einträgen an einer Stelle beschrieben, ungenaue Datumsangaben. |
| `formular.py`, `fotos.py` | Bearbeiten-Formular und Verkleinern hochgeladener Fotos. |
| `sprache.py`, `sprachen/` | Texte der Oberfläche: Englisch im Code, jede weitere Sprache als eine Datei. |
| `service.py` | Alle Aktionen. Web und KI benutzen dieselben. |
| `ki.py` | MCP-Schnittstelle unter `/mcp`. |
| `web.py`, `auth.py` | Oberfläche und Anmeldung über OpenID Connect. |

Regeln:

- Eine neue Art von Eintrag braucht nur eine Zeile in `eintraege.py`. Formular, Verlauf, Suche, Export und KI kennen sie dann.
- Es gibt eine Sprache für die ganze Installation. Übersetzt wird erst bei der Anzeige: Die üblichen Labels sind Typen der vCard, der Verlauf speichert nur Werte. Umschalten ändert deshalb keine Daten, nur die Titel im Geburtstagskalender werden neu berechnet. Was der Nutzer selbst eingegeben hat, wird nie übersetzt.
- Werkzeuge und Feldnamen der KI-Schnittstelle bleiben in jeder Sprache gleich, ihre Beschreibungen sind englisch.
- Kontaktwege stehen in der vCard (`URL`, `IMPP`) und gehen an die Geräte. Einträge, Essen und Todestag bleiben in der Anwendung.
- Kreise (Familie, Freunde, Arbeit, eigene) sind Kategorien der vCard und gehen deshalb an die Geräte mit.
- „Zu ergänzen“ ist, wer weder „Woher“ noch eine Beziehung hat, nicht verstorben ist und nicht übersprungen wurde.
- Das Netz zeigt die Familie als Stammbaum nach Generationen, Freunde und Arbeit daneben. Beim Zeigen leuchten nur vorhandene Linien auf. Die Anordnung rechnet `netz-ordnung.js`, das Zeichnen und Bedienen liegt in `netz.js`.
- Dieselbe Personenansicht (`person.html`) steht in allen drei Ansichten. Ohne JavaScript bleiben Links und Formulare benutzbar, nur das Netz braucht es.
- Die Notiz steht in der vCard und ist überall dieselbe. „Woher“, Geschlecht, verstorben und Beziehungen gibt es nur in der Anwendung.
- Der Geburtstagskalender wird nach jeder Änderung und beim Start vollständig aus den Kontakten berechnet. Geschrieben wird nur, was abweicht.
- Radicales eigene Geburtstagsansicht wird nicht benutzt: Sie übergeht Geburtstage in der Form `--0506` und bietet keine Abgleichmarke.
- Überschreiben ohne passenden Versionsstand (`If-Match`) wird abgelehnt.
- Das Adressbuch als Ganzes lässt sich über eine App nicht löschen oder ersetzen.
- Beziehungen gelöschter Kontakte bleiben verborgen erhalten und sind nach dem Wiederherstellen wieder da.

## Reihenfolge

1. Abgleich, 2. Kontakte und Beziehungen, 3. KI und Anmeldung, 4. Oberfläche und Export, 5. Probe mit beiden Apps, 6. Betrieb und Umzug (nur nach Freigabe).
