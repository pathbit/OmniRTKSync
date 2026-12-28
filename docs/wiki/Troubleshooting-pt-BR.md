# Solução de problemas

[English](Troubleshooting.md) | Português (Brasil) | [Español](Troubleshooting-es.md)

Sintomas concretos, o que eles de fato significam e o que fazer.

---

## "O cron rodou várias vezes e nunca renovou o token do Antigravity"

**Em geral não é um bug.** Um token só é renovado quando a validade restante cai abaixo de
`REFRESH_MARGIN` (padrão 900 s = 15 min). Uma conexão que mostra *24 min* restantes é corretamente
deixada em paz — renovar cedo demais gastaria rotações de refresh token à toa.

O painel informa isso conexão por conexão, no modal de detalhes que o botão **Detalhes** da tabela
de conexões abre:

> Fora da margem de 15 min: renovação prevista em ~9 min

**Quando *é* um problema:** o diagnóstico nesse modal diz outra coisa.

| Diagnóstico | Significado | O que fazer |
| :--- | :--- | :--- |
| `Sem expiração registrada` | A conexão não tem `expires_at`. | Será renovada na próxima varredura; se persistir, confira se o gateway gravou o campo. |
| `A validade gravada não pode ser lida` | `expires_at` guarda um valor que não é uma data. | Corrija no gateway, ou reconecte a conta. |
| `Token expirado` | A renovação está na hora, mas não teve sucesso. | Abra **Logs** no cartão do agendador — o ciclo que falhou traz o erro do provedor. |
| `Instância local não respondeu ao catálogo de modelos` | O Ollama/vLLM local está fora do ar. | Confira a instância e o `baseUrl` dela. |

Se você quer que a renovação aconteça mais cedo, aumente a margem em vez de encurtar o intervalo:

```
REFRESH_MARGIN=1800     # renova nos últimos 30 minutos
```

---

## O Ollama local aparece, mas sem os modelos

A conexão é classificada como **Local** e sondada em `/api/tags` e `/v1/models`. Se a lista de
modelos estiver vazia:

- A conexão não tem `baseUrl` — o gateway o guarda no registro do provedor; confira na interface
  do OmniRoute.
- O contêiner não alcança a instância no host. De dentro do contêiner, `localhost` é o contêiner,
  não a sua máquina. Use `host.docker.internal` (Docker Desktop), o IP do host na LAN ou o nome do
  serviço, se a instância roda em Docker na mesma rede.
- A instância exige uma chave de API que a conexão não carrega.
- A instância responde com um redirecionamento (`http` para `https`, uma barra no fim) e exige
  chave. A chave é enviada só para o endereço guardado, nunca para o destino do redirecionamento, e
  a mensagem termina em `after a redirect: the key is not sent to the address the instance pointed at`.
  Grave o endereço final em `baseUrl`.

Uma instância local que não responde é marcada como `unreachable` e mostra o selo
**Inacessível** — de propósito, para que uma instância morta não seja informada como saudável em
silêncio.

---

## O painel mostra dados antigos

A página é renderizada no servidor e servida com `Cache-Control: no-store`, então recarregar sempre
relê o banco.

Se os números ainda parecerem errados, pode ser que o sincronizador não esteja gravando nada —
confira `GET /healthz`, [abaixo](#healthz-responde-503).

---

## `/healthz` responde 503

| Resposta | Significado | Correção |
| :--- | :--- | :--- |
| `200 OK` | O banco é o deste gateway, este processo consegue lê-lo e gravá-lo, e o gateway responde. | — |
| `503 DATABASE_NOT_READY` | O arquivo em `DB_PATH` ainda não existe, não é o banco deste gateway, ou não pode ser lido e gravado pelo usuário do contêiner. | Rode `--status`: ele imprime o motivo. Os casos estão em [Variantes de gateway](Gateway-Variants-pt-BR.md). |
| `503 GATEWAY_SERVICE_UNREACHABLE` | O banco está bem e o gateway não responde em `OMNIROUTE_URL`. Qualquer status HTTP abaixo de 500 conta como resposta; o resultado fica em cache por 30 s. | Corrija o endereço ou suba o gateway. |

---

## Log: `Nothing was written: the stored credential could not be decrypted with the key in use`

**Causa.** A chave em uso não é a que o gateway usou para cifrar — em geral uma
`STORAGE_ENCRYPTION_KEY` digitada ou gerada em vez de copiada. Nada é gravado, e `--once` sai com
`1`. A mesma causa dá `Encrypted refresh token (enc:v1) that the key in use cannot decrypt: nothing
was sent to the provider`. Uma conta cujos tokens ainda estão guardados em texto claro recebe a
mesma linha quando a chave em uso, ou a falta de chave, não abre nenhum dos valores que o gateway
cifrou na tabela: texto claro não prova chave nenhuma, então o resto da tabela é consultado.

**Correção.** Deixe a variável vazia, ou defina-a com a chave do próprio gateway; nunca defina uma
chave nova num volume que já tem dados. De onde a chave é lida, em cada gateway:
[Variantes de gateway](Gateway-Variants-pt-BR.md).

---

## `... does not have the OmniRoute schema`

**Causa.** O arquivo em `DB_PATH` é o banco de outro projeto, ou falta uma tabela ou coluna de que
este sincronizador precisa. Nada é lido nem gravado.

**Correção.** Aponte `DB_PATH` para o `storage.sqlite` de um gateway suportado. A lista, e as
mensagens exatas, estão em [Variantes de gateway](Gateway-Variants-pt-BR.md).

---

## `This gateway keeps its state in JSON files`

**Causa.** A pasta do `DB_PATH` guarda os arquivos JSON de estado do omniroute-rust e nenhum
`storage.sqlite`. **Correção.** Nenhuma: esse gateway não é suportado. Veja
[Variantes de gateway](Gateway-Variants-pt-BR.md).

---

## `No permission to read ...` ou `No permission to access ...`

**Causa.** O usuário do contêiner não é o dono dos arquivos do gateway; a mensagem cita os dois
uids. **Correção.** Defina o `user:` do serviço do sincronizador com o uid do processo do gateway
(`"1000:1000"` no exemplo). Com um arquivo que pode ser lido mas não gravado, `--status` lista as
conexões e sai com `1`, `/healthz` responde `503 DATABASE_NOT_READY` e toda escrita falha.

---

## `Recovery credential generated ..., but it could not be written`

**Causa.** O processo não consegue gravar em `DATA_DIR` (por padrão, a pasta do `DB_PATH`). A
credencial de recuperação só existe até o processo terminar e não pode ser lida.

**Correção.** Dê ao serviço um `user:` que consiga gravar ali, aponte `DATA_DIR` para uma pasta em
que ele possa gravar, ou defina `DASHBOARD_RECOVERY_HASH`. `DATA_DIR` precisa estar no
`environment:` do serviço: o compose de exemplo não a passa a partir do `.env`.

---

## O cartão de modelos diz que o banco do gateway não guarda nenhum modelo sincronizado

**Causa.** O cartão lê a lista que o gateway guarda no próprio banco (`key_value`, namespace
`syncedAvailableModels`), não `/v1/models`. Ela fica vazia até o gateway registrar um modelo ali.

**Correção.** Nada no sincronizador. O heterion-router nunca guarda essa lista: veja
[Variantes de gateway](Gateway-Variants-pt-BR.md).

---

## Esqueci a senha do painel

Entre com o usuário `admin` e a **credencial de recuperação** como senha. O valor nunca é escrito no
log; ele está num arquivo ao lado do banco:

```bash
docker exec omnirtk-sync cat /app/data/.dashboard_recovery
```

Para fixar o seu próprio valor em vez de depender do gerado, defina `DASHBOARD_RECOVERY_HASH` no
`.env` e recrie o contêiner. Veja [Autenticação](Authentication-pt-BR.md).

---

## O painel se recusa a trocar a senha (`409 Conflict` na API)

O serviço está em modo headless: `DASHBOARD_PASSWORD` está definida no ambiente, o que faz do
ambiente a fonte da verdade. Troque lá e reinicie, ou deixe-a vazia para devolver o controle ao
painel.

---

## Os arquivos de log não são gravados

O log em arquivo é de melhor esforço — o sincronizador nunca se recusa a subir por causa dele. Na
inicialização você verá:

```
[LOG] Log file unavailable in /app/logs: [Errno 13] Permission denied: '/app/logs/omnirtksync.log'
```

Corrija as permissões do volume, ou aponte `LOG_DIR` para um lugar em que se possa gravar. Os
eventos continuam indo para o stdout enquanto `LOG_TO_STDOUT=1`.

---

## Os sincronizadores disputam a mesma porta

Eles escutam na **9090 dentro do próprio contêiner**, de propósito. Só a porta publicada no host
muda: `9091` para o 9RTKSync, `9092` para o OmniRTKSync, `9093` para o LiteLlmRTKSync. Se você mudou
`WEB_PORT`, mude em um contêiner só — não há motivo para as portas internas serem diferentes.

---

## O gateway continua pulando conexões

São três causas diferentes, que vale a pena distinguir:

- **Trava de rate limit vencida.** O sincronizador remove `rate_limited_until` depois que o prazo
  passa; procure `Expired rate-limit lock removed` nos **Logs** do agendador. Um limite em curso não
  é mexido, e uma renovação não o remove.
- **Um estado que o gateway decidiu.** Uma conta que o gateway marcou como `banned`, `expired`,
  `deactivated` ou `credits_exhausted`, ou uma desativada no gateway, não é reativada pelo
  sincronizador. Resolva no gateway.
- **Um bug de interpretação do lado do gateway.** Os dois gateways upstream tinham um bug em que uma
  validade de credencial em certos formatos desligava em silêncio a renovação proativa deles. Veja
  [Correções no upstream](Upstream-Fixes-pt-BR.md).
