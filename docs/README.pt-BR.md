<div align="center">

# quota-saver

**Seu limite de 5 horas acaba antes do trabalho? Faça ele durar mais.**

Para Codex (GPT-6.3-Astra e outros) e Claude Code. Um comando, todas as suas máquinas, sem proxy.

[English](../README.md) · [简体中文](README.zh-CN.md) · [日本語](README.ja.md) · [한국어](README.ko.md) · [Español](README.es.md) · [Français](README.fr.md) · [Deutsch](README.de.md) · **Português**

<img src="images/hero-en.png" alt="quota-saver (dados de exemplo)" width="860">

</div>

## Por que o Astra consome seu limite

Cada requisição envia a conversa inteira de novo, com cada arquivo que o agente leu e cada log de teste que ele imprimiu.

Pela [tabela oficial do Codex](https://help.openai.com/en/articles/20001106-codex-rate-card), o GPT-6.3 Astra custa 10 créditos por milhão de tokens de entrada em cache. Com 240k tokens de contexto, **cada requisição custa cerca de 2,4 créditos antes de o modelo escrever uma palavra**. Um agente pode fazer centenas de requisições em uma tarde, e o Codex só compacta por volta de 245k.

O quota-saver mantém esse contexto menor automaticamente e mostra quanto economizou.

## Instalação

```bash
curl -fsSL https://raw.githubusercontent.com/mcndvf/quota-saver/main/install.sh | bash
```

Quer ver antes? Isto abre o monitor com dados de exemplo e não instala nada:

```bash
git clone https://github.com/mcndvf/quota-saver && python3 quota-saver/quota_saver.py demo
```

Ou deixe com o seu agente. Cole isto no Codex ou no Claude Code:

> Leia https://raw.githubusercontent.com/mcndvf/quota-saver/main/AGENTS.md, me diga o que o quota-saver vai mudar e depois configure nesta máquina.

## O que você ganha

| | |
|---|---|
| **Compactação antecipada** | O Codex compacta em 120k tokens e o Claude Code em 250k, reenviando menos contexto antigo. |
| **Saídas mais curtas** | Logs longos são encurtados antes de entrar no contexto. No Claude Code, as linhas de erro são mantidas. |
| **Ajudantes mais baratos** | No Claude Code, busca de código e testes podem ir para subagentes Haiku. |
| **Alerta de ritmo** | Mostra a que horas o limite vai acabar no ritmo atual. |
| **Todas as máquinas juntas** | O limite é da conta, então o uso de cada Mac e Linux é somado em uma só janela. |
| **Conta honesta** | O custo de compactar e reler arquivos é descontado. Enquanto não compensar, você vê um número negativo. |

<div align="center"><img src="images/mini-en.png" alt="dados de exemplo" width="500"><br><sub>A janela flutuante no macOS fica sempre visível enquanto você trabalha. Dados de exemplo.</sub></div>

## Quanto economiza?

Depende da duração das suas sessões. Comparamos cerca de 45 dias de logs reais com a configuração padrão:

|  | Limite economizado (estimativa) |
|---|---|
| Codex, máquina com sessões longas | 19–23% |
| Codex, máquina com sessões curtas | cerca de 4% |
| Claude Code | 8–12% |

São estimativas a partir de logs passados, não um experimento controlado nem uma promessa. O seu número aparece no monitor. Se você já abre uma sessão nova para cada tarefa pequena, o ganho será pequeno.

## Todas as suas máquinas

Se você já acessa por `ssh` com chave, rode isto na máquina que você mais olha:

```bash
python3 ~/.quota-saver/quota_saver.py fleet me@desktop me@linux-box
```

Ele instala em cada uma, conecta e verifica se estão online. Use `--jump me@gateway` se precisar passar por outra máquina.

## Para scripts e agentes

```bash
python3 ~/.quota-saver/quota_saver.py status --json
```

```bash
python3 ~/.quota-saver/quota_saver.py status --tool codex --min 20
```

Termina com código 3 quando resta menos de 20%, para que um script possa adiar um trabalho grande. O restante está em [AGENTS.md](../AGENTS.md).

## Mudanças e desinstalação

Altera as configurações do Claude Code e do Codex (com backup, mantendo os valores que você já definiu) e adiciona dois subagentes e um serviço em segundo plano. [Lista completa](../README.md#what-it-changes). Para desfazer tudo:

```bash
python3 ~/.quota-saver/quota_saver.py uninstall
```

## Privacidade

- Nunca lê nem repassa seu login. O Codex e o Claude Code consultam o limite por conta própria.
- Sem telemetria e sem servidor nosso. O monitor só abre na sua própria máquina.
- As máquinas trocam apenas contagens de tokens, nomes de modelos e de pastas de projeto pela rede local, nunca conversas. As mensagens são assinadas, mas **não criptografadas**: use uma rede confiável.

## Bom saber

- Compactar antes significa que o agente trabalha mais cedo a partir de um resumo. Se ele esquecer detalhes em tarefas longas, aumente: `optimize --codex-window 180000`.
- O hook de lembrete do Codex precisa da sua aprovação uma vez em `/hooks`. A economia funciona sem ele.
- macOS e Linux. Windows não é suportado; WSL não foi testado.

Projeto independente, sem vínculo com OpenAI ou Anthropic. [Licença MIT](../LICENSE). Issues e PRs são bem-vindos.

**Se ele ajudar você a passar mais uma tarde sem bater no limite, uma ⭐ ajuda outras pessoas a encontrá-lo.**
