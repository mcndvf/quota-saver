<div align="center">

# quota-saver

**¿Tu límite de 5 horas se acaba antes que el trabajo? Haz que dure más.**

Para Codex (GPT-6.3-Astra y otros) y Claude Code. Un comando, todos tus equipos, sin proxy.

[English](../README.md) · [简体中文](README.zh-CN.md) · [日本語](README.ja.md) · [한국어](README.ko.md) · **Español** · [Français](README.fr.md) · [Deutsch](README.de.md) · [Português](README.pt-BR.md)

<img src="images/hero-en.png" alt="quota-saver (datos de ejemplo)" width="860">

</div>

## Por qué Astra consume tu límite tan rápido

Cada petición vuelve a enviar toda la conversación, con cada archivo que leyó el agente y cada registro de pruebas que imprimió.

Según la [tarifa oficial de Codex](https://help.openai.com/en/articles/20001106-codex-rate-card), GPT-6.3 Astra cuesta 10 créditos por millón de tokens de entrada en caché. Con 240k tokens de contexto, **cada petición cuesta unos 2,4 créditos antes de que el modelo escriba una palabra**. Un agente puede hacer cientos de peticiones en una tarde, y Codex solo compacta al llegar a unos 245k.

quota-saver mantiene ese contexto más pequeño de forma automática y te muestra cuánto ahorró.

## Instalación

```bash
curl -fsSL https://raw.githubusercontent.com/mcndvf/quota-saver/main/install.sh | bash
```

¿Prefieres verlo antes? Esto abre el monitor con datos de ejemplo y no instala nada:

```bash
git clone https://github.com/mcndvf/quota-saver && python3 quota-saver/quota_saver.py demo
```

O deja que lo haga tu agente. Pega esto en Codex o Claude Code:

> Lee https://raw.githubusercontent.com/mcndvf/quota-saver/main/AGENTS.md, dime qué va a cambiar quota-saver y luego configúralo en este equipo.

## Qué obtienes

| | |
|---|---|
| **Compactación temprana** | Codex compacta a los 120k tokens y Claude Code a los 250k, así se reenvía menos contexto antiguo. |
| **Salidas más cortas** | Los registros largos se recortan antes de entrar en el contexto. En Claude Code se conservan las líneas de error. |
| **Ayudantes más baratos** | En Claude Code, buscar código y ejecutar pruebas puede ir a subagentes Haiku. |
| **Aviso de ritmo** | Te dice a qué hora se acabará el límite a la velocidad actual. |
| **Todos los equipos juntos** | El límite es de la cuenta, así que el uso de cada Mac y Linux se suma en una sola ventana. |
| **Cuentas honestas** | Se resta el coste de compactar y de releer archivos. Si aún no compensa, verás un número negativo. |

<div align="center"><img src="images/mini-en.png" alt="datos de ejemplo" width="500"><br><sub>La ventana flotante de macOS, siempre visible mientras trabajas. Datos de ejemplo.</sub></div>

## ¿Cuánto ahorra?

Depende de lo largas que sean tus sesiones. Comparamos unos 45 días de registros reales con la configuración por defecto:

|  | Límite ahorrado (estimación) |
|---|---|
| Codex, equipo con sesiones largas | 19–23% |
| Codex, equipo con sesiones cortas | cerca del 4% |
| Claude Code | 8–12% |

Son estimaciones a partir de registros pasados, no un experimento controlado ni una promesa. Tu cifra aparece en el monitor. Si ya abres una sesión nueva para cada tarea pequeña, el ahorro será escaso.

## Todos tus equipos

Si ya puedes entrar por `ssh` con clave, ejecuta esto en el equipo que más miras:

```bash
python3 ~/.quota-saver/quota_saver.py fleet me@desktop me@linux-box
```

Lo instala en cada uno, los conecta y comprueba que estén en línea. Usa `--jump me@gateway` si hay que pasar por otra máquina.

## Para scripts y agentes

```bash
python3 ~/.quota-saver/quota_saver.py status --json
```

```bash
python3 ~/.quota-saver/quota_saver.py status --tool codex --min 20
```

Termina con código 3 si queda menos del 20%, para que un script pueda aplazar un trabajo grande. El resto está en [AGENTS.md](../AGENTS.md).

## Cambios y desinstalación

Modifica la configuración de Claude Code y Codex (con copia de seguridad y respetando los valores que ya elegiste) y añade dos subagentes y un servicio en segundo plano. [Lista completa](../README.md#what-it-changes). Para deshacerlo todo:

```bash
python3 ~/.quota-saver/quota_saver.py uninstall
```

## Privacidad

- Nunca lee ni reenvía tus credenciales. Codex y Claude Code consultan el límite por sí mismos.
- Sin telemetría y sin servidor nuestro. El monitor solo se abre en tu propio equipo.
- Entre equipos solo se intercambian recuentos de tokens, nombres de modelos y de carpetas de proyecto por la red local, nunca conversaciones. Los mensajes van firmados pero **no cifrados**: usa una red de confianza.

## Conviene saber

- Compactar antes significa que el agente trabaja antes con un resumen. Si olvida detalles en tareas largas, súbelo: `optimize --codex-window 180000`.
- El hook de aviso de Codex requiere que lo apruebes una vez en `/hooks`. El ahorro funciona sin él.
- macOS y Linux. Windows no es compatible; WSL no se ha probado.

Proyecto independiente, sin relación con OpenAI ni Anthropic. [Licencia MIT](../LICENSE). Se agradecen issues y PR.

**Si te ayuda a aguantar una tarde más sin tocar el límite, una ⭐ ayuda a que otros lo encuentren.**
