<div align="center">

# quota-saver

**일이 끝나기도 전에 5시간 한도가 바닥나나요? 더 오래 쓰게 해 드립니다.**

Codex(GPT-6.3-Astra 등)와 Claude Code 지원. 명령 하나로 모든 컴퓨터에 설치하며 프록시를 쓰지 않습니다.

[English](../README.md) · [简体中文](README.zh-CN.md) · [日本語](README.ja.md) · **한국어** · [Español](README.es.md) · [Français](README.fr.md) · [Deutsch](README.de.md) · [Português](README.pt-BR.md)

<img src="images/hero-en.png" alt="quota-saver (예시 데이터)" width="860">

</div>

## Astra 한도가 빨리 닳는 이유

요청할 때마다 대화 전체가 다시 전송됩니다. 에이전트가 읽은 파일과 출력한 테스트 로그도 모두 포함됩니다.

[Codex 공식 요율](https://help.openai.com/en/articles/20001106-codex-rate-card)에서 GPT-6.3 Astra의 캐시된 입력은 100만 토큰당 10크레딧입니다. 컨텍스트가 24만 토큰이면 **모델이 한 글자도 쓰기 전에 요청마다 약 2.4크레딧**이 듭니다. 에이전트는 반나절에 수백 번 요청할 수 있는데, Codex는 기본적으로 약 24.5만 토큰이 되어야 압축합니다.

quota-saver는 컨텍스트를 자동으로 작게 유지하고 얼마나 아꼈는지 보여 줍니다.

## 설치

```bash
curl -fsSL https://raw.githubusercontent.com/mcndvf/quota-saver/main/install.sh | bash
```

먼저 화면만 보고 싶다면 예시 데이터로 모니터를 열어 보세요. 아무것도 설치하지 않습니다.

```bash
git clone https://github.com/mcndvf/quota-saver && python3 quota-saver/quota_saver.py demo
```

에이전트에게 맡겨도 됩니다. Codex나 Claude Code에 붙여 넣으세요.

> https://raw.githubusercontent.com/mcndvf/quota-saver/main/AGENTS.md 를 읽고 quota-saver가 무엇을 바꾸는지 알려 준 다음 이 컴퓨터에 설치해 줘.

## 제공하는 기능

| | |
|---|---|
| **더 이른 압축** | Codex는 12만, Claude Code는 25만 토큰에서 압축해 매번 다시 보내는 내용을 줄입니다. |
| **짧아진 도구 출력** | 긴 테스트·빌드 로그를 줄여서 컨텍스트에 넣습니다. Claude Code에서는 오류 줄을 남깁니다. |
| **저렴한 도우미** | Claude Code에서 코드 검색과 테스트 실행을 Haiku 서브에이전트에 맡길 수 있습니다. |
| **속도 경고** | 지금 속도라면 몇 시에 바닥나는지 미리 알려 줍니다. |
| **모든 컴퓨터 합산** | 한도는 계정 단위이므로 모든 Mac과 Linux의 사용량을 한 창에 모읍니다. |
| **정직한 계산** | 압축과 파일 다시 읽기에 든 비용도 뺍니다. 아직 본전이 아니면 음수로 표시됩니다. |

<div align="center"><img src="images/mini-en.png" alt="예시 데이터" width="500"><br><sub>macOS 플로팅 창. 작업하는 동안 항상 맨 앞에 있습니다. 예시 데이터.</sub></div>

## 얼마나 아끼나요

세션 길이에 따라 다릅니다. 약 45일치 실제 로그를 기본 설정과 비교해 계산했습니다.

|  | 아낀 한도(추정) |
|---|---|
| Codex, 긴 세션이 많은 컴퓨터 | 19–23% |
| Codex, 짧은 세션이 많은 컴퓨터 | 약 4% |
| Claude Code | 8–12% |

과거 로그로 계산한 추정치이며 대조 실험도, 보장도 아닙니다. 본인의 수치는 모니터에서 볼 수 있습니다. 이미 작은 작업마다 새 세션을 연다면 효과가 작습니다.

## 모든 컴퓨터에 설치

키로 `ssh` 접속이 되는 컴퓨터라면, 가장 자주 보는 컴퓨터에서 실행하세요.

```bash
python3 ~/.quota-saver/quota_saver.py fleet me@desktop me@linux-box
```

각 컴퓨터에 설치하고 연결한 뒤 온라인인지 확인합니다. 다른 서버를 거쳐야 하면 `--jump me@gateway`를 추가하세요.

## 스크립트와 에이전트용

```bash
python3 ~/.quota-saver/quota_saver.py status --json
```

```bash
python3 ~/.quota-saver/quota_saver.py status --tool codex --min 20
```

남은 한도가 20%보다 적으면 종료 코드 3을 반환하므로 큰 작업을 미룰 수 있습니다. 자세한 내용은 [AGENTS.md](../AGENTS.md)를 보세요.

## 변경 사항과 제거

Claude Code와 Codex 설정을 바꾸고(먼저 백업하며 직접 정한 값은 유지) 서브에이전트 2개와 백그라운드 서비스를 추가합니다. [전체 목록](../README.md#what-it-changes). 모두 되돌리려면:

```bash
python3 ~/.quota-saver/quota_saver.py uninstall
```

## 개인정보

- 로그인 정보를 읽거나 전달하지 않습니다. 한도는 Codex와 Claude Code가 직접 조회합니다.
- 원격 측정도, 저희 서버도 없습니다. 모니터는 본인 컴퓨터에서만 열립니다.
- 컴퓨터끼리는 로컬 네트워크에서 토큰 수, 모델 이름, 프로젝트 폴더 이름만 주고받고 대화 내용은 보내지 않습니다. 서명은 하지만 **암호화하지 않으므로** 신뢰할 수 있는 네트워크에서 쓰세요.

## 알아 두기

- 일찍 압축하면 에이전트가 더 일찍 요약본으로 일합니다. 긴 작업에서 세부 사항을 잊으면 `optimize --codex-window 180000`으로 올리세요.
- Codex 알림 훅은 `/hooks`에서 한 번 승인해야 합니다. 승인하지 않아도 절약은 작동합니다.
- macOS와 Linux를 지원합니다. Windows는 지원하지 않으며 WSL은 테스트하지 않았습니다.

독립 프로젝트이며 OpenAI, Anthropic과 관련이 없습니다. [MIT 라이선스](../LICENSE). 이슈와 PR을 환영합니다.

**한도에 걸리지 않고 반나절을 더 버텼다면 ⭐ 하나가 다른 사람에게도 도움이 됩니다.**
