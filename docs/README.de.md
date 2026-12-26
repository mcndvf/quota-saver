<div align="center">

# quota-saver

**Dein 5-Stunden-Limit ist weg, bevor die Arbeit fertig ist? So hält es länger.**

Für Codex (GPT-6.3-Astra und andere) und Claude Code. Ein Befehl, alle Rechner, kein Proxy.

[English](../README.md) · [简体中文](README.zh-CN.md) · [日本語](README.ja.md) · [한국어](README.ko.md) · [Español](README.es.md) · [Français](README.fr.md) · **Deutsch** · [Português](README.pt-BR.md)

<img src="images/hero-en.png" alt="quota-saver (Beispieldaten)" width="860">

</div>

## Warum Astra dein Limit auffrisst

Jede Anfrage schickt das ganze Gespräch noch einmal, mit jeder Datei, die der Agent gelesen hat, und jedem Testprotokoll.

Laut [Codex-Preisliste](https://help.openai.com/en/articles/20001106-codex-rate-card) kostet GPT-6.3 Astra 10 Credits pro Million gecachter Eingabetokens. Bei 240k Tokens Kontext **kostet jede Anfrage rund 2,4 Credits, bevor das Modell ein Wort schreibt**. Ein Agent kann an einem Nachmittag Hunderte Anfragen stellen, und Codex komprimiert standardmäßig erst bei etwa 245k.

quota-saver hält den Kontext automatisch kleiner und zeigt dir, was es gespart hat.

## Installation

```bash
curl -fsSL https://raw.githubusercontent.com/mcndvf/quota-saver/main/install.sh | bash
```

Erst ansehen? Das öffnet den Monitor mit Beispieldaten und installiert nichts:

```bash
git clone https://github.com/mcndvf/quota-saver && python3 quota-saver/quota_saver.py demo
```

Oder überlass es deinem Agenten. Füge das in Codex oder Claude Code ein:

> Lies https://raw.githubusercontent.com/mcndvf/quota-saver/main/AGENTS.md, sag mir, was quota-saver ändert, und richte es dann auf diesem Rechner ein.

## Was du bekommst

| | |
|---|---|
| **Frühere Komprimierung** | Codex komprimiert bei 120k Tokens, Claude Code bei 250k. So wird weniger alter Kontext erneut gesendet. |
| **Kürzere Ausgaben** | Lange Test- und Build-Logs werden gekürzt, bevor sie in den Kontext kommen. In Claude Code bleiben Fehlerzeilen erhalten. |
| **Günstigere Helfer** | In Claude Code können Codesuche und Testläufe an Haiku-Subagenten gehen. |
| **Tempowarnung** | Du siehst vorher, wann das Limit beim aktuellen Tempo erreicht ist. |
| **Alle Rechner zusammen** | Das Limit gilt pro Konto, deshalb wird die Nutzung von jedem Mac und Linux-Rechner in einem Fenster addiert. |
| **Ehrliche Rechnung** | Die Kosten für das Komprimieren und erneute Lesen werden abgezogen. Solange es sich nicht gelohnt hat, siehst du eine negative Zahl. |

<div align="center"><img src="images/mini-en.png" alt="Beispieldaten" width="500"><br><sub>Das schwebende Fenster auf macOS bleibt beim Arbeiten im Vordergrund. Beispieldaten.</sub></div>

## Wie viel spart es?

Das hängt von der Länge deiner Sitzungen ab. Wir haben rund 45 Tage echter Logs mit den Standardeinstellungen verglichen:

|  | Gespartes Limit (Schätzung) |
|---|---|
| Codex, Rechner mit langen Sitzungen | 19–23 % |
| Codex, Rechner mit kurzen Sitzungen | etwa 4 % |
| Claude Code | 8–12 % |

Das sind Schätzungen aus alten Logs, kein kontrolliertes Experiment und kein Versprechen. Deine eigene Zahl steht im Monitor. Wenn du ohnehin für jede kleine Aufgabe eine neue Sitzung startest, bringt es wenig.

## Alle deine Rechner

Wenn du sie schon per `ssh` mit Schlüssel erreichst, führe das auf dem Rechner aus, den du am häufigsten ansiehst:

```bash
python3 ~/.quota-saver/quota_saver.py fleet me@desktop me@linux-box
```

Es installiert sich überall, verbindet die Rechner und prüft, ob sie online sind. Mit `--jump me@gateway` geht es über einen Zwischenrechner.

## Für Skripte und Agenten

```bash
python3 ~/.quota-saver/quota_saver.py status --json
```

```bash
python3 ~/.quota-saver/quota_saver.py status --tool codex --min 20
```

Endet mit Code 3, wenn weniger als 20 % übrig sind, damit ein Skript große Aufgaben verschieben kann. Alles Weitere steht in [AGENTS.md](../AGENTS.md).

## Änderungen und Deinstallation

Ändert die Einstellungen von Claude Code und Codex (mit Backup, deine eigenen Werte bleiben) und ergänzt zwei Subagenten und einen Hintergrunddienst. [Vollständige Liste](../README.md#what-it-changes). Alles rückgängig machen:

```bash
python3 ~/.quota-saver/quota_saver.py uninstall
```

## Datenschutz

- Deine Anmeldedaten werden nie gelesen oder weitergegeben. Codex und Claude Code fragen das Limit selbst ab.
- Keine Telemetrie, kein Server von uns. Der Monitor öffnet sich nur auf deinem eigenen Rechner.
- Rechner tauschen im lokalen Netz nur Tokenzahlen, Modellnamen und Projektordnernamen aus, nie Gespräche. Nachrichten sind signiert, aber **nicht verschlüsselt**: Nutze ein vertrauenswürdiges Netz.

## Gut zu wissen

- Früher komprimieren heißt, dass der Agent früher mit einer Zusammenfassung arbeitet. Vergisst er bei langen Aufgaben Details, erhöhe den Wert: `optimize --codex-window 180000`.
- Den Erinnerungs-Hook von Codex musst du einmal in `/hooks` freigeben. Das Sparen funktioniert auch ohne.
- macOS und Linux. Windows wird nicht unterstützt, WSL ist ungetestet.

Unabhängiges Projekt, nicht mit OpenAI oder Anthropic verbunden. [MIT-Lizenz](../LICENSE). Issues und PRs sind willkommen.

**Wenn es dich ohne Limit durch einen weiteren Nachmittag bringt, hilft ein ⭐ anderen, es zu finden.**
