# Painel

[English](Dashboard.md) | Português (Brasil) | [Español](Dashboard-es.md)

O painel é **renderizado no servidor**. O HTML chega com os dados já embutidos; o navegador nunca
consulta o banco SQLite, e a página funciona com JavaScript desligado. jQuery e Bootstrap só dão
conforto — os modais, o menu suspenso e a desativação de um botão depois do clique.

Fica em **http://localhost:9092** (porta interna 9090), atrás do formulário `/login`; clientes que não pedem HTML usam HTTP Basic
Auth.

---

## Disposição

| Seção | O que mostra |
| :--- | :--- |
| Aviso de segurança | Só enquanto nenhuma senha foi definida, pela tela ou com `DASHBOARD_PASSWORD`. |
| Cartões de métricas | Total de conexões, contas OAuth, chaves de API, combos registrados. |
| Cartão do gateway | URL do gateway, status HTTP, latência, resumo do banco, **Testar conexão**. |
| Cartão do agendador | Estado, próxima execução, tokens renovados, último resultado, **Logs**. |
| Tabela de conexões | Provedor, nome, tipo, saúde, validade restante, **Detalhes** (botão que abre o modal com o diagnóstico da renovação). |
| Combos de resiliência | Combos registrados e a cascata de modelos de cada um. |
| Modelos cadastrados | O que o OmniRoute sincronizou: vazio até que os modelos de uma conexão sejam sincronizados lá. |

---

## Atualização da tela

Cada controle é uma requisição HTTP de verdade que redireciona de volta para a página recém
renderizada (POST-Redirect-GET), então o que você vê depois de uma ação é o estado novo, nunca um
em cache.

| Controle | Efeito |
| :--- | :--- |
| **Sincronizar agora** | Dispara um ciclo do agendador na hora e informa o que mudou. A execução entra no histórico junto com as automáticas. |
| **Testar conexão** | Invalida o cache de 30 s da sondagem e chama o gateway de verdade. |

A página é servida com `Cache-Control: no-store, must-revalidate`, então recarregar no navegador
sempre chega ao servidor.

---

## Diagnóstico da renovação

Cada conexão diz por que foi ou não renovada, no modal que o botão **Detalhes** dela abre:

| Diagnóstico | Significado |
| :--- | :--- |
| `Fora da margem de 15 min: renovação prevista em ~9 min` | Saudável. O token ainda está longe de vencer. |
| `Dentro da margem de 15 min: será renovada na próxima varredura` | A renovação está na hora e vai acontecer. |
| `Token expirado: renovação será tentada na próxima varredura` | Passou do prazo — confira os logs do agendador se persistir. |
| `Sem expiração registrada: será renovada na próxima varredura` | O gateway não guardou validade. |
| `A validade gravada não pode ser lida` | O valor guardado não é uma data; a linha mostra `Validade ilegível`. |
| `Chave estática: não expira, nada a renovar` | Provedor de chave de API. |
| `Instância local respondeu com 4 modelo(s)` | Provedor local, acessível. |
| `Instância local não respondeu ao catálogo de modelos` | Provedor local fora do ar. |
| `No address stored for this connection: not checked` | Não há o que sondar: o gateway guarda o endereço em outro lugar, ou o provedor não tem um. Nada é gravado. |

A margem vem de `REFRESH_MARGIN`.

Para uma chave estática ou uma instância local, a coluna **Última renovação** e o modal de detalhes
mostram quando o resultado da verificação foi registrado pela última vez (`Resultado registrado`).
Um resultado que não mudou não é gravado de novo, então o horário é o da última mudança, ou do
teste de conexão do próprio OmniRoute, não o do último ciclo.

---

## Logs do agendador

**Logs**, no cartão do agendador, abre o histórico por ciclo. Cada entrada se expande nas ações que
aquele ciclo produziu — renovações, autocorreções, erros de provedor. Um ciclo que falhou é marcado
em vermelho, na lista e com um selo no próprio botão.

Um ciclo sem nada a fazer aparece exatamente assim, em vez de uma tela vazia que você teria de
interpretar.

O histórico em memória guarda os últimos ciclos; o registro durável é o log em arquivo
(veja [Logs](Logging-pt-BR.md)).

---

## Idioma

Instalações novas começam em **English**; **Português** e **Español** estão no menu de bandeiras.
Uma instalação atualizada da 1.1.0 em que ninguém tinha escolhido um idioma continua em português.
A escolha é salva em `ui_prefs.sqlite`, um banco do próprio sincronizador, nunca no banco do
gateway; o navegador guarda uma cópia num cookie e no armazenamento dele. Uma tradução que falte
cai no inglês.

---

## Provedores locais

Uma instância Ollama, vLLM ou LM Studio é reconhecida como **Local**, mesmo com uma chave de API de
fachada, e a linha dela traz o `baseUrl` e
os modelos que a instância de fato serve, descobertos por `/api/tags` ou `/v1/models`.

Uma instância que para de responder é marcada como `unreachable` e mostra o selo **Inacessível**,
em vez de ser dada como saudável.

Uma conexão sem chave nem token é sondada no endereço que tiver. Ela aparece como **Local** quando
esse endereço é `localhost`, `127.0.0.1`, `0.0.0.0`, `::1`, `host.docker.internal`, um nome
`.local` ou um nome de host de uma palavra só, como um serviço do Docker (`http://ollama:11434`).

---

## Segurança

Nenhum access token, refresh token ou chave de API é renderizado. Publique a porta só em
`127.0.0.1`; veja [Autenticação](Authentication-pt-BR.md#reforço-de-segurança).

---

## Endpoints JSON

Mantidos para automação; o próprio painel não os usa.

| Endpoint | Método | Função |
| :--- | :--- | :--- |
| `/healthz` | GET | Sondagem de saúde sem autenticação: `200 OK`, `503 DATABASE_NOT_READY` ou `503 GATEWAY_SERVICE_UNREACHABLE`. O significado de cada um está em [Solução de problemas](Troubleshooting-pt-BR.md#healthz-responde-503). |
| `/api/status` | GET | Estado em JSON. `status` é sempre `online`; `gatewayReachable` diz se o gateway responde (`true`, `false` ou `null` quando nenhum endereço de gateway está definido). |
| `/api/cron-status` | GET | Estado e histórico do agendador. |
| `/api/sync` | POST | Dispara uma passada de sincronização. |
| `/api/cron-run` | POST | Dispara um ciclo do agendador. |
