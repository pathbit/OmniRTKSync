# Autenticação

[English](Authentication.md) | Português (Brasil) | [Español](Authentication-es.md)

Navegadores entram pelo formulário `/login` e recebem um cookie de sessão, válido por oito horas ou
até a saída, que o encerra no servidor. Clientes
que não pedem HTML (`curl`, monitores) usam HTTP Basic Auth. Os dois seguem a mesma regra,
implementada em [`src/omni_rtksync/auth.py`](https://github.com/pathbit/OmniRTKSync/blob/main/src/omni_rtksync/auth.py)
e coberta por `tests/test_auth_recovery.py`.

---

## A regra

Uma tentativa de login é aceita quando vale **qualquer** um destes casos:

1. **As credenciais guardadas conferem.** Depois que uma senha é definida pela tela, essas
   credenciais salvas são o único caminho normal.
2. **`DASHBOARD_USER` e `DASHBOARD_PASSWORD` conferem.** Com `DASHBOARD_PASSWORD` definida, o que a
   tela guardou é ignorado ([modo headless](#modo-headless)). Com ela vazia, esta regra não aceita
   nada: não há senha de fábrica.
3. **O usuário é `admin` e a senha é a credencial de recuperação.** É o caminho de emergência,
   independentemente do que esteja guardado.

Com o **Login local** desligado ([Entrada federada](Single-Sign-On-pt-BR.md)), só o terceiro é
verificado, e apenas por HTTP Basic. Qualquer outra coisa é inválida. Todas as comparações usam
`hmac.compare_digest`, então uma senha errada não vaza informação pelo tempo de resposta.

```
                   ┌──────────────────────────┐
 admin + hash ────►│  sempre aceito           │
                   └──────────────────────────┘
                   ┌──────────────────────────┐
 há guardadas ────►│  só as guardadas         │
                   └──────────────────────────┘
                   ┌──────────────────────────┐
 nada guardado ───►│  credencial recuperação  │
                   └──────────────────────────┘
```

---

## Primeiro acesso

**Não existe senha de fábrica.** Um padrão estático é uma credencial pública: ele vai no README, é
copiado para toda implantação e é a primeira coisa que alguém tenta. Por isso o painel não tem
nenhuma.

Na primeira inicialização, uma credencial de recuperação aleatória é gerada, gravada em
`<DB_PATH dir>/.dashboard_recovery` com modo `0600`, e **nunca é impressa no log** — o stdout do
contêiner costuma ser coletado, encaminhado e lido por muita gente. Leia uma vez:

```bash
docker exec <container> cat /app/data/.dashboard_recovery
```

Entre com o usuário `admin` e esse valor e depois defina a sua própria senha na tela. Até lá, o
painel mostra um aviso de segurança.

Trocar a senha pede a atual. Uma sessão aberta com a credencial de recuperação pede só a nova: é o
caminho de volta depois de esquecer a senha.
Numa sessão de navegador, o `POST /api/change-password` a recebe como `currentPassword`.
Uma senha nova tem de 8 a 20 caracteres, com uma letra maiúscula, uma minúscula, um número e um
caractere especial.

Para pular tudo isso, defina `DASHBOARD_USER` e `DASHBOARD_PASSWORD` no ambiente
(veja [Modo headless](#modo-headless)), ou fixe o seu próprio valor de recuperação com
`DASHBOARD_RECOVERY_HASH`.

---

## Modo headless

Definir `DASHBOARD_PASSWORD` no ambiente faz de `DASHBOARD_USER` e `DASHBOARD_PASSWORD` a
**fonte da verdade**. `DASHBOARD_USER` sozinho não faz.

- As credenciais salvas pela tela (em `ui_prefs.sqlite`) são ignoradas.
- O painel se recusa a trocar a senha, com uma mensagem dizendo de onde vêm as credenciais;
  `POST /api/change-password` responde `409 Conflict`.

Sem isso, uma única troca de senha pela tela deixaria as duas variáveis inertes para sempre — o
arquivo venceria para sempre, e um contêiner reimplantado manteria a senha antiga.

Para devolver o controle ao painel, remova as duas variáveis e reinicie.

---

## Recuperação de emergência

Se a senha da tela se perder, entre com o usuário **`admin`** e a **credencial de recuperação** como
senha.

**De onde vem o hash**

1. De `DASHBOARD_RECOVERY_HASH`, se definida. Fixe aqui o seu valor para implantações
   reproduzíveis. O compose de exemplo o passa a partir do `.env`.
2. Caso contrário, um valor aleatório gerado na primeira inicialização, gravado em
   `.dashboard_recovery` junto dos outros arquivos de estado do painel, com modo `0600`. O log
   nomeia o arquivo, nunca o valor:

```
[AUTH] Recovery credential generated for user 'admin'. Read it with: docker exec <container> cat /app/data/.dashboard_recovery  (or set your own with DASHBOARD_RECOVERY_HASH)
```

**Recuperar**

```bash
docker exec omnirtk-sync cat /app/data/.dashboard_recovery
```

**Observações**

- O caminho de recuperação só aceita o usuário `admin`. O hash sozinho, com qualquer outro usuário,
  é recusado.
- Uma credencial de recuperação vazia nunca concede acesso — uma senha em branco não pode virar
  chave mestra.
- Se o diretório não puder ser escrito, o hash é gerado em memória e vive apenas durante aquela
  execução do processo; o serviço sobe mesmo assim.

---

## Reforço de segurança

O painel e o banco SQLite que ele lê nunca podem ser acessíveis pela internet.

- Publique a porta só no loopback: `"127.0.0.1:9092:9090"`. O compose de exemplo já faz isso.
- A própria página é servida com `Cache-Control: no-store`, `X-Frame-Options: DENY`,
  `X-Content-Type-Options: nosniff` e `Referrer-Policy: same-origin`.
- `/api/status` não envia o cabeçalho `Access-Control-Allow-Origin`, então outro site não consegue
  lê-lo de um navegador.
- A página renderizada nunca contém access tokens, refresh tokens nem chaves de API — só provedor,
  nome, tipo, saúde e validade restante.
- Se precisar de acesso remoto, ponha o painel atrás de uma VPN ou de um proxy reverso que
  autentique. Não exponha a porta 9092 diretamente.
