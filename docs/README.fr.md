<div align="center">

# quota-saver

**Votre limite de 5 heures s'épuise avant la fin du travail ? Faites-la durer.**

Pour Codex (GPT-6.3-Astra et autres) et Claude Code. Une commande, toutes vos machines, sans proxy.

[English](../README.md) · [简体中文](README.zh-CN.md) · [日本語](README.ja.md) · [한국어](README.ko.md) · [Español](README.es.md) · **Français** · [Deutsch](README.de.md) · [Português](README.pt-BR.md)

<img src="images/hero-en.png" alt="quota-saver (données d'exemple)" width="860">

</div>

## Pourquoi Astra épuise votre limite

Chaque requête renvoie toute la conversation, avec chaque fichier lu par l'agent et chaque journal de test affiché.

Selon la [grille tarifaire de Codex](https://help.openai.com/en/articles/20001106-codex-rate-card), GPT-6.3 Astra coûte 10 crédits par million de tokens d'entrée en cache. Avec 240k tokens de contexte, **chaque requête coûte environ 2,4 crédits avant que le modèle n'écrive un mot**. Un agent peut faire des centaines de requêtes en un après-midi, et Codex ne compacte par défaut que vers 245k.

quota-saver garde ce contexte plus petit, automatiquement, et vous montre ce qu'il a économisé.

## Installation

```bash
curl -fsSL https://raw.githubusercontent.com/mcndvf/quota-saver/main/install.sh | bash
```

Envie de voir d'abord ? Ceci ouvre le moniteur avec des données d'exemple et n'installe rien :

```bash
git clone https://github.com/mcndvf/quota-saver && python3 quota-saver/quota_saver.py demo
```

Ou confiez-le à votre agent. Collez ceci dans Codex ou Claude Code :

> Lis https://raw.githubusercontent.com/mcndvf/quota-saver/main/AGENTS.md, dis-moi ce que quota-saver va modifier, puis installe-le sur cette machine.

## Ce que vous obtenez

| | |
|---|---|
| **Compactage anticipé** | Codex compacte à 120k tokens et Claude Code à 250k : moins d'ancien contexte est renvoyé. |
| **Sorties plus courtes** | Les longs journaux sont raccourcis avant d'entrer dans le contexte. Dans Claude Code, les lignes d'erreur sont conservées. |
| **Assistants moins chers** | Dans Claude Code, la recherche de code et les tests peuvent passer par des sous-agents Haiku. |
| **Alerte de rythme** | Vous savez à quelle heure la limite sera atteinte au rythme actuel. |
| **Toutes les machines ensemble** | La limite est liée au compte : l'usage de chaque Mac et Linux est additionné dans une seule fenêtre. |
| **Des comptes honnêtes** | Le coût du compactage et de la relecture des fichiers est déduit. Tant que ce n'est pas rentable, le chiffre est négatif. |

<div align="center"><img src="images/mini-en.png" alt="données d'exemple" width="500"><br><sub>La fenêtre flottante sur macOS reste au premier plan pendant le travail. Données d'exemple.</sub></div>

## Combien ça économise ?

Cela dépend de la longueur de vos sessions. Nous avons comparé environ 45 jours de journaux réels aux réglages par défaut :

|  | Limite économisée (estimation) |
|---|---|
| Codex, machine aux sessions longues | 19–23 % |
| Codex, machine aux sessions courtes | environ 4 % |
| Claude Code | 8–12 % |

Ce sont des estimations tirées de journaux passés, ni une expérience contrôlée ni une promesse. Votre propre chiffre est dans le moniteur. Si vous ouvrez déjà une nouvelle session pour chaque petite tâche, le gain sera faible.

## Toutes vos machines

Si vous pouvez déjà vous y connecter en `ssh` par clé, lancez ceci sur la machine que vous regardez le plus :

```bash
python3 ~/.quota-saver/quota_saver.py fleet me@desktop me@linux-box
```

L'outil s'installe sur chacune, les relie et vérifie qu'elles sont en ligne. Ajoutez `--jump me@gateway` s'il faut passer par une autre machine.

## Pour les scripts et les agents

```bash
python3 ~/.quota-saver/quota_saver.py status --json
```

```bash
python3 ~/.quota-saver/quota_saver.py status --tool codex --min 20
```

Se termine avec le code 3 s'il reste moins de 20 %, pour qu'un script puisse reporter une grosse tâche. Le reste est dans [AGENTS.md](../AGENTS.md).

## Modifications et désinstallation

Modifie les réglages de Claude Code et Codex (après sauvegarde, en gardant vos propres valeurs) et ajoute deux sous-agents et un service en arrière-plan. [Liste complète](../README.md#what-it-changes). Pour tout annuler :

```bash
python3 ~/.quota-saver/quota_saver.py uninstall
```

## Confidentialité

- Vos identifiants ne sont jamais lus ni transmis. Codex et Claude Code interrogent eux-mêmes la limite.
- Aucune télémétrie, aucun serveur à nous. Le moniteur ne s'ouvre que sur votre machine.
- Vos machines n'échangent que des nombres de tokens, des noms de modèles et de dossiers de projet sur le réseau local, jamais les conversations. Les messages sont signés mais **non chiffrés** : utilisez un réseau de confiance.

## Bon à savoir

- Compacter plus tôt signifie que l'agent travaille plus tôt à partir d'un résumé. S'il oublie des détails sur de longues tâches, augmentez : `optimize --codex-window 180000`.
- Le hook de rappel de Codex doit être approuvé une fois dans `/hooks`. Les économies fonctionnent sans lui.
- macOS et Linux. Windows n'est pas pris en charge ; WSL n'a pas été testé.

Projet indépendant, sans lien avec OpenAI ni Anthropic. [Licence MIT](../LICENSE). Issues et PR bienvenues.

**S'il vous fait tenir un après-midi de plus sans atteindre la limite, une ⭐ aide les autres à le trouver.**
